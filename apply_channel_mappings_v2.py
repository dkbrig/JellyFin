#!/usr/bin/env python3

import argparse
import getpass
import json
import os
import sys

from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from urllib.error import HTTPError, URLError

os.umask(0o077)

BASE_DIR = Path(__file__).resolve().parent

PROPOSED_FILE = BASE_DIR / "channel-mappings-proposed.json"

BACKUP_DIR = BASE_DIR / "backups"

SERVER_URL = os.environ.get(
    "JELLYFIN_URL",
    "http://127.0.0.1:30013"
).rstrip("/")

PROVIDER_ID = "ffe16e74a9ea49cc8d7d46e6fd8c0edd"

EXPECTED_SERVER = "chili_jellyfin"

EXPECTED_PROVIDER_PATH = (
    "https://vcicio.github.io/US-EPG/states/TX.xml.gz"
)

parser = argparse.ArgumentParser(
    description="Safely apply Jellyfin Live TV channel mappings."
)

parser.add_argument(
    "--apply",
    action="store_true",
    help="Apply mappings. Default is read-only dry run."
)

parser.add_argument(
    "--limit",
    type=int,
    help="Limit the number of new mappings."
)

parser.add_argument(
    "--override-file", type=Path,
    help="JSON file authorizing specific automatic mapping replacements."
)

args = parser.parse_args()

if args.limit is not None and args.limit < 1:
    parser.error("--limit must be greater than zero")

API_KEY = os.environ.get("JELLYFIN_API_KEY")

if not API_KEY:
    API_KEY = getpass.getpass("Jellyfin API key: ")

if not API_KEY:
    sys.exit("ERROR: No API key supplied.")

TIMESTAMP = datetime.now(timezone.utc).strftime(
    "%Y%m%dT%H%M%S%fZ"
)

def api_request(path, method="GET", payload=None):

    headers = {
        "Authorization": f'MediaBrowser Token="{API_KEY}"',
        "Accept": "application/json"
    }

    body = None

    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = Request(
        SERVER_URL + path,
        data=body,
        headers=headers,
        method=method
    )

    try:
        with urlopen(request, timeout=120) as response:

            if response.status != 200:
                raise RuntimeError(
                    f"{method} {path}: "
                    f"Unexpected HTTP {response.status}"
                )

            raw = response.read()

            return json.loads(raw) if raw else None

    except HTTPError as exc:
        raise RuntimeError(
            f"{method} {path}: HTTP {exc.code}"
        ) from exc

    except URLError as exc:
        raise RuntimeError(
            f"{method} {path}: {exc.reason}"
        ) from exc


def save_json(path, data):

    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
        f.write("\n")


def get_configuration():

    return api_request("/System/Configuration/livetv")


def get_mapping_options():

    query = urlencode({
        "providerId": PROVIDER_ID
    })

    return api_request(
        f"/LiveTv/ChannelMappingOptions?{query}"
    )


def get_explicit_mappings(options):

    return {
        entry["Name"]: entry["Value"]
        for entry in options.get("Mappings", [])
    }


def sort_key(item):

    return tuple(
        int(part)
        for part in item[0].removeprefix("hdhr_").split(".")
    )


def main():

    print("JELLYFIN LIVE TV CHANNEL MAPPING")
    print("=" * 90)

    print(
        "MODE:",
        "APPLY" if args.apply else "LIVE DRY RUN"
    )

    print("Server URL:", SERVER_URL)
    print("Provider ID:", PROVIDER_ID)

    overrides = {}
    if args.override_file:
        with args.override_file.open(encoding="utf-8") as f:
            overrides = json.load(f)
        if not isinstance(overrides, dict) or not overrides:
            raise RuntimeError("Override file must contain a nonempty object.")
        for tid, entry in overrides.items():
            if (not isinstance(entry, dict)
                or set(entry) != {"expected_old", "replacement"}
                or not all(isinstance(v, str) and v for v in entry.values())
                or entry["expected_old"] == entry["replacement"]):
                raise RuntimeError(f"Invalid override: {tid}")
        proposed = {tid: entry["replacement"] for tid, entry in overrides.items()}
    else:
        with PROPOSED_FILE.open(encoding="utf-8") as f:
            proposed = json.load(f)

    # Verify that we are connected to the intended server.

    server = api_request("/System/Info")

    print("Server name:", server.get("ServerName"))
    print("Server version:", server.get("Version"))

    if server.get("ServerName") != EXPECTED_SERVER:
        raise RuntimeError(
            "Connected to an unexpected Jellyfin server."
        )

    # Verify the intended XMLTV provider.

    config = get_configuration()

    provider = next(
        (
            item
            for item in config.get("ListingProviders", [])
            if item.get("Id") == PROVIDER_ID
        ),
        None
    )

    if not provider:
        raise RuntimeError("XMLTV provider not found.")

    if provider.get("Type", "").lower() != "xmltv":
        raise RuntimeError("Unexpected provider type.")

    if provider.get("Path") != EXPECTED_PROVIDER_PATH:
        raise RuntimeError("Unexpected XMLTV provider URL.")

    # Retrieve current mappings directly from Jellyfin.

    options = get_mapping_options()

    tuners = {
        channel["Id"]: channel
        for channel in options["TunerChannels"]
    }

    providers = {
        channel["Id"]: channel
        for channel in options["ProviderChannels"]
    }

    explicit = get_explicit_mappings(options)

    effective_before = {
        channel_id: channel["ProviderChannelId"]
        for channel_id, channel in tuners.items()
        if channel.get("ProviderChannelId")
    }

    counts = Counter()
    pending = []

    print("\nLIVE VALIDATION")
    print("-" * 90)

    for tuner_id, provider_id in sorted(
        proposed.items(), key=sort_key
    ):

        tuner = tuners.get(tuner_id)
        guide = providers.get(provider_id)

        if not tuner:
            status = "INVALID_TUNER"

        elif not guide:
            status = "INVALID_PROVIDER"

        elif tuner_id in explicit:

            if (explicit[tuner_id] == provider_id
                and tuner.get("ProviderChannelId") == provider_id):
                status = "ALREADY_MAPPED"
            else:
                status = "PROTECTED_MANUAL"

        elif tuner_id in overrides:
            if tuner.get("ProviderChannelId") != overrides[tuner_id]["expected_old"]:
                status = "STALE_OVERRIDE"
            else:
                status = "OVERRIDE_AUTO"
                pending.append({
                    "ProviderId": PROVIDER_ID,
                    "TunerChannelId": tuner_id,
                    "ProviderChannelId": provider_id
                })

        elif tuner.get("ProviderChannelId"):

            if tuner["ProviderChannelId"] == provider_id:
                status = "ALREADY_MAPPED"
            else:
                status = "PROTECTED_AUTO"

        else:
            status = "ADD"

            pending.append({
                "ProviderId": PROVIDER_ID,
                "TunerChannelId": tuner_id,
                "ProviderChannelId": provider_id
            })

        counts[status] += 1

        tuner_name = tuner["Name"] if tuner else tuner_id
        guide_name = guide["Name"] if guide else provider_id

        print(
            f"{tuner_name:<22} "
            f"{status:<20} "
            f"{guide_name}"
        )

    blocked = sum(
        counts[status]
        for status in (
            "INVALID_TUNER",
            "INVALID_PROVIDER",
            "PROTECTED_MANUAL",
            "PROTECTED_AUTO",
            "STALE_OVERRIDE"
        )
    )

    print("\nVALIDATION SUMMARY")
    print("-" * 50)

    print("Proposed mappings:", len(proposed))
    print("Pending additions:", counts["ADD"])
    print("Pending overrides:", counts["OVERRIDE_AUTO"])
    print("Already mapped:", counts["ALREADY_MAPPED"])
    print("Blocked mappings:", blocked)

    if blocked:
        raise RuntimeError(
            "Validation failed. No changes applied."
        )

    selected = (
        pending[:args.limit]
        if args.limit is not None
        else pending
    )

    print("Selected for this run:", len(selected))

    if not args.apply:

        print("\nDRY RUN COMPLETE")
        print("No production changes were made.")
        return

    if not selected:

        print("\nNothing to apply.")
        return

    # Create fresh backups before modifying anything.

    BACKUP_DIR.mkdir(mode=0o700, exist_ok=True)

    config_backup = (
        BACKUP_DIR / f"livetv-prechange-{TIMESTAMP}.json"
    )

    options_backup = (
        BACKUP_DIR / f"mappings-prechange-{TIMESTAMP}.json"
    )

    journal = (
        BACKUP_DIR / f"mapping-journal-{TIMESTAMP}.jsonl"
    )

    save_json(config_backup, config)
    save_json(options_backup, options)

    print("\nPRE-CHANGE BACKUPS")
    print(config_backup)
    print(options_backup)
    print("Change journal:", journal)

    print("\nAPPLYING MAPPINGS")
    print("-" * 90)

    applied = {}

    try:

        with journal.open("x", encoding="utf-8") as log:

            for index, payload in enumerate(selected, 1):

                tuner_id = payload["TunerChannelId"]
                provider_id = payload["ProviderChannelId"]

                print(
                    f"[{index}/{len(selected)}] "
                    f"{tuner_id} -> {provider_id}",
                    flush=True
                )

                # Recheck live state immediately before each write.
                fresh = get_mapping_options()
                fresh_explicit = get_explicit_mappings(fresh)
                fresh_tuner = next((c for c in fresh["TunerChannels"]
                                    if c["Id"] == tuner_id), None)
                expected_old = overrides.get(tuner_id, {}).get("expected_old")
                if (fresh_tuner is None or tuner_id in fresh_explicit
                    or (fresh_tuner.get("ProviderChannelId") or None) != expected_old
                    or not any(c["Id"] == provider_id for c in fresh["ProviderChannels"])):
                    raise RuntimeError(f"Live state changed before write: {tuner_id}")

                log.write(json.dumps({
                    "status": "ATTEMPT",
                    "expected_old": expected_old,
                    "request": payload
                }) + "\n")

                log.flush()
                os.fsync(log.fileno())

                result = api_request(
                    "/LiveTv/ChannelMappings",
                    method="POST",
                    payload=payload
                )

                log.write(json.dumps({
                    "status": "RESPONSE",
                    "request": payload,
                    "response": result
                }) + "\n")

                log.flush()
                os.fsync(log.fileno())

                if not isinstance(result, dict):
                    raise RuntimeError(
                        f"Unexpected response for {tuner_id}"
                    )

                if (
                    result.get("Id") != tuner_id
                    or result.get("ProviderChannelId")
                    != provider_id
                ):
                    raise RuntimeError(
                        f"Mapping response mismatch: {tuner_id}"
                    )

                applied[tuner_id] = provider_id

                print("    SUCCESS", flush=True)

    finally:

        # Export the resulting state even after a partial failure.

        print("\nRETRIEVING POST-CHANGE STATE")

        final_config = get_configuration()
        final_options = get_mapping_options()

        save_json(
            BACKUP_DIR / f"livetv-postchange-{TIMESTAMP}.json",
            final_config
        )

        save_json(
            BACKUP_DIR / f"mappings-postchange-{TIMESTAMP}.json",
            final_options
        )

    # Verify all previously configured mappings remain intact.

    final_explicit = get_explicit_mappings(final_options)

    final_effective = {
        channel["Id"]: channel.get("ProviderChannelId")
        for channel in final_options["TunerChannels"]
    }

    expected_explicit = {**explicit, **applied}

    errors = []

    for tuner_id, provider_id in expected_explicit.items():

        if final_explicit.get(tuner_id) != provider_id:
            errors.append(
                f"Explicit mapping mismatch: {tuner_id}"
            )

    for tuner_id, provider_id in {**effective_before, **applied}.items():

        if final_effective.get(tuner_id) != provider_id:
            errors.append(
                f"Original mapping changed: {tuner_id}"
            )

    for tuner_id, provider_id in applied.items():

        if final_effective.get(tuner_id) != provider_id:
            errors.append(
                f"New mapping not effective: {tuner_id}"
            )

    final_providers = {
        channel["Id"]
        for channel in final_options["ProviderChannels"]
    }

    mapped = sum(
        1 for provider_id in final_effective.values()
        if provider_id in final_providers
    )

    total = len(final_effective)

    print("\nFINAL VERIFICATION")
    print("=" * 50)

    print("Mappings applied:", len(applied))
    print("Explicit mappings:", len(final_explicit))
    print("Mapped channels:", mapped)
    print("Total tuner channels:", total)

    if total:
        print(f"Mapping coverage: {100 * mapped / total:.1f}%")

    print("Verification errors:", len(errors))

    if errors:

        for error in errors:
            print("ERROR:", error)

        raise RuntimeError("Post-change verification failed.")

    print("\nSUCCESS")
    print("All unrelated original mappings were preserved.")
    print("All new mappings were verified.")
    print("Pre-change and post-change backups saved.")


if __name__ == "__main__":

    try:
        main()

    except Exception as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        sys.exit(1)
