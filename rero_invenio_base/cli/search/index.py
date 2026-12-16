# SPDX-FileCopyrightText: Fondation RERO+
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Click Search index command-line utilities."""

import json
import sys
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pprint import pformat

import click
from invenio_search import current_search, current_search_client
from invenio_search.cli import search_version_check, with_appcontext
from jsonpatch import make_patch
from opensearch_dsl import Index
from opensearchpy.exceptions import NotFoundError, OpenSearchException, RequestError, TransportError

from .task import task_failure


def _exit_unknown_resources(resources):
    """Report resources that have no registered mapping and exit 1.

    :param resources: names of the unknown resources.
    """
    click.secho(f"Unknown resource(s): {', '.join(resources)}.", fg="red")
    click.secho(f"Available: {', '.join(sorted(current_search.aliases))}", fg="yellow")
    sys.exit(1)


def _resource_mapping(resource):
    """Return the single index name and mapping file registered for a resource.

    Exits 1 when the resource is unknown, or when it groups several mappings,
    since a single new index cannot hold them all.

    :param resource: alias name, e.g. 'documents'.
    :returns: tuple of the registered index name and its mapping file path.
    """
    if not (mappings := current_search.aliases.get(resource)):
        _exit_unknown_resources([resource])
    if len(mappings) > 1:
        click.secho(
            f"Resource '{resource}' has several mappings ({', '.join(sorted(mappings))}): "
            "use a resource with a single one.",
            fg="red",
        )
        sys.exit(1)
    return next(iter(mappings.items()))


def _create_index(index_name, f_mapping, exit_code=1):
    """Create a Search index from a mapping file, log the result, exit on failure.

    :param index_name: name of the index to create.
    :param f_mapping: path to the mapping file.
    :param exit_code: exit code used when the creation fails.
    """
    try:
        with open(f_mapping) as mapping_file:
            current_search_client.indices.create(index=index_name, body=json.load(mapping_file))
        click.secho(f"Index {index_name} created.", fg="green")
    except Exception as err:
        click.secho(f"ERROR CREATE: {err}", fg="red")
        sys.exit(exit_code)


def _watch_reindex_task(task, interval, verbose):
    """Watch a reindex task until completion.

    The interval paces the polling loop only, it is never sent to Search as a
    timeout.

    :param task: task id returned by the reindex API.
    :param interval: seconds to wait between two status polls.
    :param verbose: print task progress on each poll.
    :returns: True on success, False if the task failed or its outcome cannot be read.
    """
    count = 0
    while True:
        try:
            res = current_search_client.tasks.get(task)
        except NotFoundError as err:
            # a finished task stays retrievable, so a missing one has an
            # unknown outcome: never take it for a success.
            click.secho(f"ERROR REINDEX: task {task} not found: {err}", fg="red")
            return False
        except RequestError as err:
            if err.error != "index_closed_exception":
                raise
            click.secho(f"ERROR REINDEX: task {task} cannot be read, the tasks index is closed.", fg="red")
            return False
        if res.get("completed"):
            break
        if verbose:
            status = res.get("task", {}).get("status", {})
            created = status.get("created", "?")
            total = status.get("total", "?")
            click.secho(f"Watching task: {task} {count} seconds ... {created}/{total}", fg="green")
        time.sleep(interval)
        count += interval
    if verbose:
        click.secho(f"Finished task: {task} {count} seconds.", fg="yellow")
        click.secho(f"{pformat(res.get('response'))}", fg="yellow")
    if failure := task_failure(res):
        click.secho(f"ERROR REINDEX: {failure}", fg="red")
        return False
    return True


def _do_reindex(src, dest, interval, verbose, label="Task"):
    """Submit a reindex task and optionally wait for it.

    :param src: source index name.
    :param dest: destination index name.
    :param interval: seconds to wait between two status polls (0 = fire and forget).
    :param verbose: print task progress on each poll.
    :param label: prefix shown before the task id.
    :returns: True on success or when fire-and-forget, False on task failures.
    """
    res = current_search_client.reindex(
        body={
            "source": {"index": src},
            "dest": {"index": dest, "version_type": "external_gte"},
        },
        wait_for_completion=False,
    )
    task = res["task"]
    click.secho(f"{label}: {task}", fg="green")
    if interval > 0:
        return _watch_reindex_task(task, interval, verbose)
    return True


@contextmanager
def _fast_copy(index, enabled):
    """Copy into an index without refreshes nor replicas, then put its settings back.

    Each refresh and each replica write slow a bulk copy down. The original
    ``refresh_interval`` and ``number_of_replicas`` are put back in any case.
    After a successful copy only, the index is refreshed and the replicas are
    waited for, so that the alias only moves to a complete index; a failed
    copy moves no alias and keeps its exit status. A cluster with too few data
    nodes for the replicas is only waited for until yellow.

    :param index: index receiving the copy.
    :param enabled: False leaves the settings untouched.
    """
    if not enabled:
        yield
        return
    settings = current_search_client.indices.get_settings(
        index=index, name="index.refresh_interval,index.number_of_replicas"
    )
    original = settings.get(index, {}).get("settings", {}).get("index", {})
    replicas = original.get("number_of_replicas", "1")
    current_search_client.indices.put_settings(
        index=index, body={"index": {"refresh_interval": "-1", "number_of_replicas": 0}}
    )
    click.secho(f"{index}: refresh and replicas disabled during the copy.", fg="yellow")
    try:
        yield
    finally:
        current_search_client.indices.put_settings(
            index=index,
            body={"index": {"refresh_interval": original.get("refresh_interval"), "number_of_replicas": replicas}},
        )
    # reached after a successful copy only: a failure leaves through the finally
    current_search_client.indices.refresh(index=index)
    data_nodes = current_search_client.cluster.health(index=index)["number_of_data_nodes"]
    status = "green" if int(replicas) < data_nodes else "yellow"
    click.secho(f"{index}: settings restored, waiting for {status}.", fg="yellow")
    # the server waits up to 1h, the client a bit longer to get its answer, a 408 when the time is over
    health = current_search_client.cluster.health(
        index=index, wait_for_status=status, params={"timeout": "1h"}, request_timeout=3660, ignore=408
    )
    if health.get("timed_out"):
        click.secho(f"{index}: still {health.get('status')} after 1h, the replicas are being copied.", fg="red")


def _switch_aliases(from_index, to_index):
    """Move all aliases from one index to another in a single atomic request.

    Searches never see the alias on both indices or on none, and each alias
    keeps its properties: filter, routing and write index.

    :param from_index: index that currently holds the aliases.
    :param to_index: index that should receive the aliases.
    :returns: list of alias names that were moved.
    """
    aliases = current_search_client.indices.get_alias(index=from_index).get(from_index, {}).get("aliases", {})
    actions = []
    for alias, properties in aliases.items():
        actions += [
            {"remove": {"index": from_index, "alias": alias}},
            {"add": {"index": to_index, "alias": alias, **properties}},
        ]
    if actions:
        current_search_client.indices.update_aliases(body={"actions": actions})
    for alias in aliases:
        click.secho(f"Alias '{alias}' → {to_index}.", fg="green")
    return list(aliases)


def _update_templates(verbose, templates):
    """Update Search templates if requested."""
    if not templates:
        return
    tbody = current_search_client.indices.get_template()
    for tmpl in current_search.put_templates():
        click.secho(f"file:{tmpl[0]}, ok: {tmpl[1]}", fg="green")
        new_tbody = current_search_client.indices.get_template()
        if patch := make_patch(tbody, new_tbody):
            click.secho("Templates are updated.", fg="green")
            if verbose:
                click.secho("Diff in templates", fg="green")
                click.echo(patch)
        else:
            click.secho("Templates did not change.", fg="yellow")


@click.group()
def index():
    """Search index commands."""


@index.command("reindex")
@with_appcontext
@search_version_check
@click.argument("source")
@click.argument("destination")
def reindex(source, destination):
    """Reindex from source.

    :param source: source index name
    :param destination: destination index name

    See: https://opensearch.org/docs/latest/api-reference/document-apis/reindex/
    """
    _do_reindex(source, destination, interval=0, verbose=False)


@index.command("open")
@with_appcontext
@click.option("-i", "--index", help="default=_all", default="*")
def open_index(index):
    """Open Search index.

    :param index: index name or pattern
    """
    try:
        i = Index(index, using=current_search_client)
        click.secho(json.dumps(i.open(), indent=2), fg="green")
    except (OpenSearchException, TransportError) as err:
        click.secho(str(err), fg="red")
        sys.exit(1)


@index.command("close")
@with_appcontext
@click.option("-i", "--index", required=True, help="Index name or pattern; '*' closes every index of the cluster.")
def close_index(index):
    """Close Search index.

    The index is required: closing every index, system ones included, must be
    asked for explicitly.

    :param index: index name or pattern
    """
    try:
        i = Index(index, using=current_search_client)
        click.secho(json.dumps(i.close(), indent=2), fg="green")
    except (OpenSearchException, TransportError) as err:
        click.secho(str(err), fg="red")
        sys.exit(1)


@index.command("switch")
@with_appcontext
@search_version_check
@click.argument("old")
@click.argument("new")
def switch_index(old, new):
    """Switch index using the Search aliases.

    :param old: full name of the old index
    :param new: full name of the fresh created index
    """
    try:
        _switch_aliases(old, new)
        click.secho("Successfully switched.", fg="green")
    except Exception as err:
        click.secho(f"ERROR SWITCH: {err}", fg="red")
        sys.exit(1)


@index.command("create")
@with_appcontext
@search_version_check
@click.option("-t", "--templates/--no-templates", "templates", is_flag=True, default=True)
@click.option("-v", "--verbose/--no-verbose", "verbose", is_flag=True, default=False)
@click.argument("resource")
@click.argument("index")
def create_index(resource, index, verbose, templates):
    """Create a new index based on the mapping of a given resource.

    :param resource: the resource such as documents.
    :param index: the index name such as documents-document-v0.0.1-20211014
    :param verbose: display additional message.
    :param templates: update also the Search templates.
    """
    _, f_mapping = _resource_mapping(resource)
    _update_templates(verbose, templates)
    _create_index(index, f_mapping)


@index.command()
@click.option("--aliases", "-a", multiple=True, help="all if not specified")
@click.option("-s", "--settings/--no-settings", "settings", is_flag=True, default=False)
@with_appcontext
def update_mapping(aliases, settings):
    """Update the mapping of a given alias.

    Every index is attempted; the command exits 1 if any of them failed.

    :param aliases: list of alias names to update
    :param settings: whether to update settings
    """
    if not aliases:
        aliases = current_search.aliases.keys()
    elif unknown := [alias for alias in aliases if alias not in current_search.aliases]:
        _exit_unknown_resources(unknown)
    failed = False
    for alias in aliases:
        for index, f_mapping in iter(current_search.aliases.get(alias).items()):
            with open(f_mapping) as mapping_file:
                mapping = json.load(mapping_file)
                try:
                    if mapping.get("settings") and settings:
                        # static settings can only change on a closed index; reopen
                        # it even if they are refused, rather than leave it offline.
                        current_search_client.indices.close(index=index)
                        try:
                            current_search_client.indices.put_settings(body=mapping.get("settings"), index=index)
                        finally:
                            current_search_client.indices.open(index=index)
                    if res := current_search_client.indices.put_mapping(body=mapping.get("mappings"), index=index):
                        if res.get("acknowledged"):
                            click.secho(f"index: {index} has been successfully updated", fg="green")
                        else:
                            click.secho(f"error: {index}: {res}", fg="red")
                            failed = True
                except TransportError as err:
                    click.secho(f"error: {index}: {err}", fg="red")
                    failed = True
    if failed:
        sys.exit(1)


@index.command("move")
@with_appcontext
@search_version_check
@click.argument("resource")
@click.argument("old")
@click.argument("new")
@click.option("-t", "--templates/--no-templates", "templates", is_flag=True, default=True)
@click.option("-v", "--verbose/--no-verbose", "verbose", is_flag=True, default=False)
@click.option("-n", "--interval", default=1, type=int, help="seconds to wait between updates")
@click.option(
    "-f",
    "--fast/--no-fast",
    "fast",
    default=True,
    help="Copy without refreshes nor replicas, put back before the switch (ignored with --interval 0).",
)
def move_index(resource, old, new, templates, verbose, interval, fast):
    """Move index using the Search resource.

    :param resource: the resource such as documents.
    :param old: full name of the old index
    :param new: full name of the fresh created index
    :param verbose: display additional message.
    :param templates: update also the Search templates.
    :param interval: seconds between reindex task polls (0 = do not wait, nor switch the aliases).
    :param fast: disable refreshes and replicas of the new index during the copy.
    """
    _, f_mapping = _resource_mapping(resource)
    try:
        _update_templates(verbose, templates)
    except Exception as err:
        click.secho(f"ERROR CREATE: {err}", fg="red")
        sys.exit(1)
    _create_index(new, f_mapping)

    # without waiting for the copy, nothing would put the settings back
    with _fast_copy(new, fast and interval > 0):
        if not _do_reindex(old, new, interval, verbose):
            sys.exit(2)

    if interval <= 0:
        # the copy has only just started: the alias would publish a partial index
        click.secho(f"Not waiting for the task: the alias stays on '{old}'.", fg="yellow")
        click.secho(f"Once the task is completed: index switch {old} {new}", fg="yellow")
        return

    try:
        _switch_aliases(old, new)
        click.secho("Successfully switched.", fg="green")
    except Exception as err:
        click.secho(f"ERROR SWITCH: {err}", fg="red")
        sys.exit(3)


def _reindex_pass(src, dest, interval, verbose, fast, label, src_label, dest_label, confirm_msg, abort_msg, exit_base):
    """Reindex src→dest, display counts, ask for confirmation, switch aliases, delete src.

    :param src: source index.
    :param dest: destination index.
    :param interval: seconds between reindex task polls (0 = fire and forget).
    :param verbose: show reindex task progress.
    :param fast: disable refreshes and replicas of dest during the copy.
    :param label: prefix shown before the reindex task id.
    :param src_label: short description of src shown in the count line.
    :param dest_label: short description of dest shown in the count line.
    :param confirm_msg: text passed to click.confirm.
    :param abort_msg: message printed when the user declines.
    :param exit_base: base exit code; switch failure = exit_base+1, delete failure = exit_base+2.
    :returns: True if completed, False if the user aborted.
    """
    # without waiting for the copy, nothing would put the settings back
    with _fast_copy(dest, fast and interval > 0):
        if not _do_reindex(src, dest, interval, verbose, label=label):
            sys.exit(exit_base)

    if interval <= 0:
        # nothing waited for the copy, so its documents are still on their way:
        # switching the alias now would publish a partial index and deleting the
        # source would take the documents away from under the running task.
        click.secho(f"Not waiting for the task: '{src}' is kept and the alias is unchanged.", fg="yellow")
        return False

    current_search_client.indices.refresh(index=dest)
    src_count = current_search_client.count(index=src).get("count", "?")
    dest_count = current_search_client.count(index=dest).get("count", "?")
    click.secho(f"  {src}: {src_count} docs  ({src_label})", fg="yellow")
    click.secho(f"  {dest}: {dest_count} docs  ({dest_label})", fg="green")

    if not click.confirm(confirm_msg):
        click.secho(abort_msg, fg="yellow")
        return False

    try:
        _switch_aliases(src, dest)
    except Exception as err:
        click.secho(f"ERROR SWITCH: {err}", fg="red")
        sys.exit(exit_base + 1)

    try:
        current_search_client.indices.delete(index=src)
        click.secho(f"Index {src} deleted.", fg="green")
    except Exception as err:
        click.secho(f"ERROR DELETE: {err}", fg="red")
        sys.exit(exit_base + 2)

    return True


@index.command("rebuild")
@with_appcontext
@search_version_check
@click.argument("resource")
@click.option("-t", "--templates/--no-templates", "templates", is_flag=True, default=True)
@click.option("-v", "--verbose/--no-verbose", "verbose", is_flag=True, default=False)
@click.option("-i", "--interval", default=1, type=int, help="seconds to wait between task updates")
@click.option(
    "-n", "--name", default=None, help="Override the destination index name (default: registered name + today's date)."
)
@click.option(
    "-p",
    "--inplace",
    is_flag=True,
    default=False,
    help="Rebuild keeping the same index name (double-move via temp index).",
)
@click.option(
    "-f",
    "--fast/--no-fast",
    "fast",
    default=True,
    help="Copy without refreshes nor replicas, put back before the switch (ignored with --interval 0).",
)
def rebuild_index(resource, templates, verbose, interval, name, inplace, fast):
    """Reindex a resource into an up-to-date index without data loss.

    Normal mode (default): migrate directly ``old → new_index`` where
    ``new_index`` is the registered name suffixed with today's date.

    Inplace mode (``--inplace``): rebuild under the same index name.  A temporary
    index is used so the alias always points to a live index: ``old → tmp`` first,
    then ``tmp → old`` after the original index is recreated fresh.

    :param resource: alias name, e.g. 'patrons'.
    :param templates: update Search templates before rebuilding.
    :param verbose: show template diffs and reindex task progress.
    :param interval: seconds between reindex task updates (0 = fire and forget).
    :param name: explicit destination index name; defaults to registered name + today's date.
    :param inplace: evacuate the current index to a temp before migrating to new_index.
    :param fast: disable refreshes and replicas of each destination during its copy.
    """
    registered_index, f_mapping = _resource_mapping(resource)
    new_index = name or f"{registered_index}-{datetime.now(UTC).strftime('%Y%m%d')}"

    try:
        old_indices = list(current_search_client.indices.get_alias(name=resource).keys())
    except NotFoundError:
        old_indices = []

    try:
        _update_templates(verbose, templates)
    except Exception as err:
        click.secho(f"ERROR TEMPLATES: {err}", fg="red")
        sys.exit(1)

    if not old_indices:
        if current_search_client.indices.exists(index=new_index):
            click.secho(f"Index {new_index} already exists but alias '{resource}' is not set. Aborting.", fg="red")
            sys.exit(1)
        click.secho(f"No existing index for '{resource}'. Creating {new_index}...", fg="yellow")
        _create_index(new_index, f_mapping)
        try:
            current_search_client.indices.put_alias(index=new_index, name=resource)
            click.secho(f"Alias '{resource}' registered.", fg="green")
        except Exception as err:
            click.secho(f"ERROR ALIAS: {err}", fg="red")
            sys.exit(1)
        return

    old_index = old_indices[0]

    if inplace:
        tmp_index = f"{old_index}-tmp-{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}"
        click.secho(f"Rebuilding '{resource}' in place: {old_index} → {tmp_index} → {old_index}", fg="green")
        _create_index(tmp_index, f_mapping)
        if not _reindex_pass(
            src=old_index,
            dest=tmp_index,
            interval=interval,
            verbose=verbose,
            fast=fast,
            label="Task (pass 1)",
            src_label="current",
            dest_label="temp",
            confirm_msg=f"Move '{old_index}' to temp before rebuilding?",
            abort_msg=f"Aborted. Temp index {tmp_index} exists — delete it manually when done.",
            exit_base=2,
        ):
            return
        src = tmp_index
        final_dest = old_index
        exit_base = 5
    else:
        if old_index == new_index:
            click.secho(f"'{resource}' already points to {new_index}. Nothing to do.", fg="green")
            return
        if current_search_client.indices.exists(index=new_index):
            click.secho(f"Index {new_index} already exists. Aborting.", fg="red")
            sys.exit(1)
        click.secho(f"Rebuilding '{resource}': {old_index} → {new_index}", fg="green")
        src = old_index
        final_dest = new_index
        exit_base = 2

    _create_index(final_dest, f_mapping, exit_code=exit_base - 1)
    _reindex_pass(
        src=src,
        dest=final_dest,
        interval=interval,
        verbose=verbose,
        fast=fast,
        label="Task (pass 2)" if inplace else "Task",
        src_label="temp" if inplace else "old",
        dest_label="rebuilt" if inplace else "new",
        confirm_msg="Switch alias back and delete temp index?" if inplace else "Switch alias and delete source index?",
        abort_msg=f"Aborted. {final_dest} was created but alias still points to {src}.",
        exit_base=exit_base,
    )


@index.command()
@click.option("-i", "--index", default="", help="all if not specified")
@click.option("-a", "--aliases", is_flag=True, default=False, help="Display aliases.")
@click.option("-m", "--mappings", is_flag=True, default=False, help="Display mappings.")
@click.option("-s", "--settings", is_flag=True, default=False, help="Display settings.")
@with_appcontext
def info(index, aliases, mappings, settings):
    """List indices of given alias.

    :param index: index name or pattern
    :param aliases: whether to display aliases
    :param mappings: whether to display mappings
    :param settings: whether to display settings
    """

    def print_info(name, data):
        """Display additional info.

        :param name: information field name
        :param data: index data dictionary
        """
        msg = pformat(data.get(name))
        click.secho(f"{name}:", fg="yellow")
        click.secho(f"{msg}", fg="yellow")

    indices = current_search_client.indices.get(f"{index}*")
    for index_name, data in indices.items():
        click.secho(f"{index_name}", fg="green")
        if aliases:
            print_info("aliases", data)
        if mappings:
            print_info("mappings", data)
        if settings:
            print_info("settings", data)
