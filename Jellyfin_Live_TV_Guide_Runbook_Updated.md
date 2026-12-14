# Jellyfin Live TV — XMLTV Guide and Channel Mapping Runbook

**Environment:** chilimac.org / TrueNAS SCALE 25.04  
**Implementation date:** December 14, 2026 (CST)  
**Status:** Implemented; final manual guide refresh successful  
**Scope:** Guide provisioning, channel mapping, safe API automation and maintenance. Network remediation is summarized only as a prerequisite.

## 1. Executive summary

Jellyfin provides live OTA television from the remote HDHomeRun FLEX 4K tuner to Swiftfin on Apple TV. A free Texas XMLTV feed supplies program listings without a subscription, additional container or external cron job. Jellyfin refreshes the guide every 12 hours. Explicit channel mappings supplement the automatic matching mechanism and correct incorrect station-level associations.

| Metric | Initial guide baseline | Final production |
|---|---:|---:|
| Jellyfin tuner channels | 115 | 114 |
| Explicit mappings | 5 | 60 |
| Automatic mappings | 36 | 32 |
| Mapped channels | 41 | 92 |
| Unmapped channels | 74 | 22 |
| Mapping coverage | 35.7% | 80.7% |

Coverage increased by 45 percentage points. Coverage measures associations, not independently verified schedule accuracy. One unusable channel was disabled at the tuner. Final manual refresh completed at 16:10:46 CST in 1m56s. Swiftfin guide usability was confirmed earlier in the implementation; final three corrected listings and the first unattended 12-hour refresh were not separately confirmed.

## 2. Architecture and production inventory

```mermaid
flowchart LR
    E[US-EPG Texas XMLTV HTTPS feed] -->|Every 12 hours| J[Jellyfin on TrueNAS]
    H[HDHomeRun Site B 10.0.0.133] --> S[Slackware Shorewall router]
    S -->|WireGuard| O[Site A OPNsense]
    O --> T[TrueNAS 192.168.48.246]
    T --> J
    J -->|Native MPEG-TS live playback and guide| A[Swiftfin Apple TV]
    P[Admin Python scripts] -->|Authenticated Jellyfin API| J
```

| Component | Production value |
|---|---|
| Jellyfin server | chili_jellyfin, 12.4.0 |
| Container | ix-jellyfin-jellyfin-1 |
| Web URL | http://truenas.chilimac.org:30013 |
| Local API URL | http://127.0.0.1:30013 |
| Docker network | ix-jellyfin_default, bridge |
| HDHomeRun | FLEX 4K, 10.0.0.133, four tuners |
| Tuner ID | 35c0e80a39b945509c31adb6813bf433 |
| XMLTV provider ID | ffe16e74a9ea49cc8d7d46e6fd8c0edd |
| Client | Swiftfin tvOS 1.7.1 |
| Administration directory | /root/jellyfin-config |

### Network prerequisite

The HDHomeRun streaming packets originated with TTL 3. After routing through Site B and Site A they reached TrueNAS with TTL 1, insufficient for Docker bridge forwarding. The permanent Site B Shorewall 5.2.7 rule in `/etc/shorewall/mangle` adds one TTL hop specifically to HDHomeRun TCP streaming traffic destined for Site A:

```text
TTL(+1):F       eth1:10.0.0.133/32   wg0+:192.168.48.0/24     tcp    -      5004
```

Verified after `shorewall reload`: WG egress TTL 3, TrueNAS ingress TTL 2. Temporary TrueNAS TTL rule and OPNsense VIP/DNAT were removed. The original tuner IP is used. Container streaming returned HTTP 200 and Swiftfin playback was confirmed smooth without transcoding. Full Site B reboot persistence was not tested. Do not recreate the temporary rules for normal operation.

## 3. Guide source selection and configuration

Two free feeds were evaluated on December 14:

| Feed | Observed size and coverage | Decision |
|---|---|---|
| EPGTalk US_local_guide.xml.gz | ~2 MiB, 291 channels, 27,297 programmes | Limited DFW coverage; not configured |
| US-EPG Texas TX.xml.gz | ~39.5 MiB, 5,540 channels, 444,212 programmes | Selected; broader DFW callsign coverage |

Texas feed: `https://vcicio.github.io/US-EPG/states/TX.xml.gz`.

The observed feed extended approximately 66 hours into the future. The publisher's update schedule and continued free availability are external dependencies, not guarantees. A statewide feed includes many unrelated channels, so station-specific mapping is important.

### Reproduce the configuration

1. In Jellyfin Dashboard → Live TV, add an HDHomeRun tuner with address `10.0.0.133` if not already present.
2. Under TV Guide Data Providers add XMLTV and enter the Texas feed URL above.
3. Save and run Dashboard → Scheduled Tasks → Refresh Guide.
4. Open Map Channels for the XMLTV provider. Confirm local station callsigns rather than assuming matching channel numbers identify the correct station.
5. Under Refresh Guide triggers configure an interval of 12 hours and remove the original 24-hour trigger. The user confirmed this configuration was completed.

No separate XMLTV downloader, cron job or additional provider is required. At the observed compressed size, two downloads per day would be about 79 MiB/day if the full feed is downloaded each time.

### Validate the feed (read-only)

```bash
curl -fL --show-error https://vcicio.github.io/US-EPG/states/TX.xml.gz -o /tmp/TX_guide.xml.gz
gzip -t /tmp/TX_guide.xml.gz
python3 - <<'PY'
import gzip, xml.etree.ElementTree as ET
with gzip.open('/tmp/TX_guide.xml.gz', 'rb') as f:
    root = ET.parse(f).getroot()
p = root.findall('programme')
print('Root:', root.tag, 'Channels:', len(root.findall('channel')), 'Programmes:', len(p))
print('Sample start:', p[0].get('start') if p else 'none')
PY
docker exec ix-jellyfin-jellyfin-1 curl -fsSI https://vcicio.github.io/US-EPG/states/TX.xml.gz
```

Check programme timestamps for current and future coverage; a valid gzip alone does not establish freshness.

## 4. Mapping strategy and implementation history

```mermaid
flowchart TD
    A[Export live configuration and mapping options] --> B[Identify missing or incorrect channels]
    B --> C[Verify broadcast identity and provider ID]
    C --> D[Prepare explicit JSON proposal]
    D --> E[Live dry run]
    E -->|Blocked| B
    E -->|Clean| F[Apply one channel]
    F --> G[Verify response and preserved mappings]
    G -->|Success| H[Apply remaining channels]
    H --> I[Refresh Guide and inspect Swiftfin]
```

Five initial manual mappings established correct local schedules: 5.1 KXAS-DT, 8.1 and 8.8 WFAA-DT, 11.1 KTVT-DT, 13.1 KERA-DT (all `.us_locals1`). These were verified in the refreshed web guide. The initial API inventory then showed 5 explicit, 36 automatic and 74 unmapped channels.

Phase 1 added 45 mappings using a read-only dry run, one-channel production test, then remaining 44. Phase 2 added seven more after checking actual broadcasts. Phase 3 corrected three automatic mappings and disabled channel 34.6. The final total is 60 explicit mappings (5 + 45 + 7 + 3).

### Refresh history

| Stage | Duration | Completion CST |
|---|---:|---|
| Initial XMLTV import | 3m45s | 14:04:38 |
| Five manual mappings | 53s | 14:19:29 |
| Phase 1 | 1m39s | 14:54:34 |
| Phase 2 | 2m11s | 15:39:28 |
| Final Phase 3 | 1m56s | 16:10:46 |

## 5. API administration and baseline exports

Create a dedicated Jellyfin API key named `LiveTV Channel Mapping` through Dashboard → API Keys. Do not put the secret in scripts, runbooks, shell history or shared logs. The tested authentication header is `Authorization: MediaBrowser Token="..."`. An initial X-Emby-Token request returned 401; the precise cause was not isolated.

TrueNAS uses Zsh; the following interactive input avoids the incompatible Bash `read -p` syntax. Use tmux or GNU screen before lengthy operations if available.

```bash
cd /root/jellyfin-config
umask 077
export JELLYFIN_URL=http://127.0.0.1:30013
printf 'Jellyfin API key: '
read -r -s JELLYFIN_API_KEY
printf '\n'
export JELLYFIN_API_KEY
PROVIDER_ID=ffe16e74a9ea49cc8d7d46e6fd8c0edd
curl -fsS -H "Authorization: MediaBrowser Token=\"${JELLYFIN_API_KEY}\"" "$JELLYFIN_URL/System/Info" | python3 -m json.tool
```

For a fresh export (recommended at closeout; not confirmed executed after the final refresh):

```bash
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
curl -fsS -H "Authorization: MediaBrowser Token=\"${JELLYFIN_API_KEY}\"" "$JELLYFIN_URL/System/Configuration/livetv" -o "livetv-final-${STAMP}.json"
curl -fsS -H "Authorization: MediaBrowser Token=\"${JELLYFIN_API_KEY}\"" "$JELLYFIN_URL/LiveTv/ChannelMappingOptions?providerId=$PROVIDER_ID" -o "mappings-final-${STAMP}.json"
python3 -m json.tool "livetv-final-${STAMP}.json" >/dev/null
python3 -m json.tool "mappings-final-${STAMP}.json" >/dev/null
```

| API endpoint | Purpose |
|---|---|
| GET /System/Info | Verify server identity and version |
| GET /System/Configuration/livetv | Export tuner and provider configuration |
| GET /LiveTv/ChannelMappingOptions?providerId=... | TunerChannels, ProviderChannels, Mappings |
| POST /LiveTv/ChannelMappings | Set one explicit association |
| GET /api-docs/openapi.json | Installed API schema (verified 12.4.0) |

POST payload fields are `ProviderId`, `TunerChannelId`, `ProviderChannelId`. The successful response includes `Id` and `ProviderChannelId`. Do not assume IDs remain unchanged after deleting/recreating a tuner or provider.

## 6. Administrative tools and safe operating procedures

| File | Purpose |
|---|---|
| channel_inventory.py | Classify baseline mappings and export inventory |
| search_provider_channels.py | Regex search of baseline provider names/IDs |
| validate_channel_mappings.py | Offline validation of initial proposals |
| apply_channel_mappings.py | Original protected add-only script |
| apply_channel_mappings_v2.py | Enhanced add-only and controlled override script |
| channel-mappings-proposed.json | Standard proposal (last used for Phase 2) |
| channel-mappings-overrides.json | Phase 3 expected-old/replacement pairs |
| backups/ | Timestamped pre/post snapshots and JSONL journals |

The enhanced script retains server/provider identity checks, dry-run default, protection of explicit mappings, expected-old validation for automatic overrides, fresh per-write rechecks, response validation and post-change verification. It uses only Python standard-library modules. The original and enhanced scripts were retained separately. The enhanced override mode was production-tested; standard add-only mode was production-tested using the original script.

### Standard additions

Create a JSON object of tuner ID to provider ID in `channel-mappings-proposed.json`. Example (already implemented; illustrative only):

```json
{"hdhr_5.3": "NBC.True.CRMZ.us2"}
```

```bash
python3 -m json.tool channel-mappings-proposed.json
./apply_channel_mappings.py | tee channel-mapping-dryrun.txt
# Only after zero blocked mappings and review:
./apply_channel_mappings.py --apply --limit 1 | tee channel-mapping-test.txt
# Only after successful verification:
./apply_channel_mappings.py --apply | tee channel-mapping-apply.txt
```

Check the script exit status as well as the output; in Zsh a pipeline's final status may reflect tee rather than Python. Immediately after a pipeline, `echo ${pipestatus[1]}` reports the first command's status in Zsh. Never proceed on an error or incomplete verification.

### Controlled automatic overrides (Phase 3)

```json
{
    "hdhr_34.1": {"expected_old": "KJJM-LD.us_locals1", "replacement": "Biz.TV.us2"},
    "hdhr_34.4": {"expected_old": "KJJM-LD.us_locals1", "replacement": "Defy.TV.us2"},
    "hdhr_34.5": {"expected_old": "KJJM-LD.us_locals1", "replacement": "365BLK.us2"}
}
```

Save as `channel-mappings-overrides.json`, mode 600. Script mode 700.

```bash
python3 -m py_compile apply_channel_mappings_v2.py
./apply_channel_mappings_v2.py --override-file channel-mappings-overrides.json | tee channel-mapping-phase3-dryrun.txt
# Historical apply sequence; do not rerun unless needed:
./apply_channel_mappings_v2.py --override-file channel-mappings-overrides.json --apply --limit 1 | tee channel-mapping-phase3-test.txt
./apply_channel_mappings_v2.py --override-file channel-mappings-overrides.json --apply | tee channel-mapping-phase3-apply.txt
```

Dry run reported 3 OVERRIDE_AUTO, zero blocked. Single test changed 34.1, then batch changed 34.4 and 34.5. Final output: 60 explicit, 92 mapped, 114 total, 80.7% coverage, zero verification errors; unrelated mappings preserved and backups saved. Re-running the same proposal should recognize the already applied explicit mappings rather than replace them. Biz TV identification was tentative from viewing; confirm actual schedule when convenient.

## 7. Backup, recovery and security

Before writes, the scripts save `backups/livetv-prechange-<UTC timestamp>.json` and `backups/mappings-prechange-<UTC timestamp>.json`. The `mapping-journal-<UTC timestamp>.jsonl` records attempted requests and responses. Post-change exports use `livetv-postchange-...` and `mappings-postchange-...`. Files are created with restrictive permissions. Keep the directory in the normal protected backup workflow; off-host backup of this directory was not verified.

The API operations are individual writes, not an atomic transaction. A partial failure may leave earlier changes applied. There is no automatic rollback and the per-write check is not a server-side compare-and-swap. Avoid simultaneous mapping edits by other administrators. On failure, stop, review journal and fresh exports, compare against pre-change state, and recover only affected associations through the Jellyfin UI or a separately reviewed API procedure. Removing an explicit override to restore automatic matching has not been tested through the API; do not assume that posting an empty ID will work. Do not blindly restore the entire Live TV configuration.

```bash
ls -lt /root/jellyfin-config/backups | head -20
unset JELLYFIN_API_KEY
```

## 8. Known guide limitations and disabled channel

- 22 channels remain unmapped; see Appendix B. They can still be playable without guide metadata.
- 4.5 Nosey displayed stale “Channel No Longer Available” metadata although Jerry Springer was observed on air. Retained pending better source.
- 34.2 and 34.3 retain KJJM-LD; infomercial observations do not establish a reliable independent schedule. 34.7 Outlaw also retains the imperfect KJJM-LD mapping; 11.4 Outlaw remains unmapped.
- BUZZR was mapped to BUZZR Stream; OTA schedule equivalence was not independently verified. Other national network feeds can differ from local schedules.
- 34.6 was disabled in the HDHomeRun lineup after a blank/failed Swiftfin stream. A 15-second HTTP sample returned 90,428 bytes (~47 kbps) but ffprobe found no usable video dimensions or audio parameters. This supports an unusable stream at test time, not a permanent outage. HDHomeRun lineup fell from 118 to 117 advertised channels; Jellyfin fell from 115 to 114. Three DRM-flagged channels appear excluded by Jellyfin (inferred from inventory comparison).
- EPGTalk had potential FOX Weather and ION Plus matches, but adding a second provider for two channels was deferred to avoid overlap and extra maintenance.

## 9. Routine operations and troubleshooting

| Symptom | Check / action |
|---|---|
| Entire guide empty or stale | Check feed HTTP response, gzip and programme dates; check scheduled task history; run Refresh Guide |
| One channel missing | Inspect mapping options and provider candidates; verify actual broadcast; use protected add workflow |
| Wrong listings | Check local callsign and subchannel network; use controlled override only for verified automatic association |
| HTTP 401 | Re-enter dedicated API key; use tested MediaBrowser header; verify server identity |
| API validation blocked | Stop; inspect live IDs and current mapping; do not bypass safeguards |
| Refresh slow | Inspect container logs; allow several minutes for statewide feed processing |
| Guide works but playback fails | Test tuner stream separately; check Docker ingress TTL and client playback; do not treat guide mapping as a transport fix |

```bash
docker logs --since 1m -f ix-jellyfin-jellyfin-1 2>&1 | grep -Ei 'guide|xmltv|refresh|error|warn'
# Ctrl-C stops log following, not Jellyfin.
docker top ix-jellyfin-jellyfin-1 -eo pid,ppid,pcpu,pmem,comm,args | grep -i '[f]fmpeg'
```

During an isolated Swiftfin playback test, no FFmpeg process is expected for the verified direct-play path. Other clients may legitimately transcode. Browser playback previously transcoded MPEG2 to H264/AAC, while Swiftfin played natively. A separate 1080i acceptance test was not documented.

## 10. Acceptance and closeout

| Check | Status |
|---|---|
| Free XMLTV provider configured and manually refreshed | Verified |
| Initial local station guide listings | Verified |
| Phase 1 guide listings and Swiftfin guide usability | Verified by user |
| Phase 2 seven mappings effective | Verified by API export |
| Phase 3 three overrides, zero errors | Verified by script output |
| Final refresh 16:10:46, 1m56s | Verified |
| 12-hour scheduled trigger configured | User confirmed |
| First unattended refresh | Not yet observed |
| Final three listings visually checked | Not separately confirmed |
| Final post-guide playback regression | Not separately confirmed; prior playback successful |

Implementation is complete. Remaining checks are routine operational validation, not blockers to using the guide. No additional provider or network change is recommended at closeout.

## Appendix A — Explicit mapping inventory

The following records reconstruct the 60 implemented explicit mappings from the session. They are a reference, not a fresh API export. Use the live export as the authoritative current state.

| Tuner ID | Provider ID | Phase |
|---|---|---|
| `hdhr_5.1` | `KXAS-DT.us_locals1` | Manual |
| `hdhr_8.1` | `WFAA-DT.us_locals1` | Manual |
| `hdhr_8.8` | `WFAA-DT.us_locals1` | Manual |
| `hdhr_11.1` | `KTVT-DT.us_locals1` | Manual |
| `hdhr_13.1` | `KERA-DT.us_locals1` | Manual |
| `hdhr_2.2` | `Daystar.Español.us2` | 1 |
| `hdhr_4.3` | `Heroes.and.Icons.Network.SD.us2` | 1 |
| `hdhr_4.4` | `Great.Entertainment.Television.us2` | 1 |
| `hdhr_5.4` | `Oxygen.True.Crime.HD.us2` | 1 |
| `hdhr_11.2` | `Start.TV.Network.us2` | 1 |
| `hdhr_13.2` | `PBS.KIDS.HD.us2` | 1 |
| `hdhr_13.4` | `WORLD.Channel.us2` | 1 |
| `hdhr_20.1` | `KBOP-LD.us_locals1` | 1 |
| `hdhr_21.1` | `KTXA-DT.us_locals1` | 1 |
| `hdhr_21.2` | `QVC.HD.us2` | 1 |
| `hdhr_21.5` | `HSN.Home.Shopping.Network.HD.us2` | 1 |
| `hdhr_23.2` | `Bounce.TV.us2` | 1 |
| `hdhr_23.3` | `ION.Mystery.us2` | 1 |
| `hdhr_23.4` | `MovieSphere.Gold.us2` | 1 |
| `hdhr_23.12` | `Bounce.TV.us2` | 1 |
| `hdhr_23.13` | `ION.Mystery.us2` | 1 |
| `hdhr_23.14` | `MovieSphere.Gold.us2` | 1 |
| `hdhr_27.5` | `HSN.Home.Shopping.Network.HD.us2` | 1 |
| `hdhr_29.1` | `KFAA-DT.us_locals1` | 1 |
| `hdhr_33.2` | `Antenna.TV.us2` | 1 |
| `hdhr_33.4` | `CHARGE!.us2` | 1 |
| `hdhr_33.5` | `Rewind.TV.us2` | 1 |
| `hdhr_47.1` | `Estrella.TV.us2` | 1 |
| `hdhr_47.3` | `CHARGE!.us2` | 1 |
| `hdhr_47.4` | `The.Nest.us2` | 1 |
| `hdhr_47.5` | `ROAR.TV.us2` | 1 |
| `hdhr_52.1` | `KFWD-DT.us_locals1` | 1 |
| `hdhr_52.3` | `SonLife.Broadcasting.Network.HD.us2` | 1 |
| `hdhr_52.5` | `Jewelry.Television.us2` | 1 |
| `hdhr_55.2` | `Me.TV.Network.us2` | 1 |
| `hdhr_55.3` | `MeTV.Toons.us2` | 1 |
| `hdhr_55.4` | `MeTV.Plus.us2` | 1 |
| `hdhr_55.6` | `Catchy.Comedy.us2` | 1 |
| `hdhr_58.3` | `TBN.Inspire.us2` | 1 |
| `hdhr_58.5` | `Positiv.TV.us2` | 1 |
| `hdhr_68.1` | `KPXD-DT.us_locals1` | 1 |
| `hdhr_68.4` | `Defy.TV.us2` | 1 |
| `hdhr_68.5` | `Busted.TV.us2` | 1 |
| `hdhr_68.6` | `Game.Show.Network.HD.us2` | 1 |
| `hdhr_68.8` | `HSN.Home.Shopping.Network.HD.us2` | 1 |
| `hdhr_122.1` | `KERA-DT.us_locals1` | 1 |
| `hdhr_122.2` | `PBS.KIDS.HD.us2` | 1 |
| `hdhr_122.3` | `Create.us2` | 1 |
| `hdhr_122.4` | `WORLD.Channel.us2` | 1 |
| `hdhr_133.1` | `KDAF-DT.us_locals1` | 1 |
| `hdhr_4.2` | `KDFI-DT.us_locals1` | 2 |
| `hdhr_5.3` | `NBC.True.CRMZ.us2` | 2 |
| `hdhr_27.3` | `BUZZR.Stream.us2` | 2 |
| `hdhr_27.4` | `KDFW-DT.us_locals1` | 2 |
| `hdhr_47.6` | `ROAR.TV.us2` | 2 |
| `hdhr_55.1` | `West.TV.us2` | 2 |
| `hdhr_58.1` | `Trinity.Broadcasting.Network.HD.us2` | 2 |
| `hdhr_34.1` | `Biz.TV.us2` | 3 |
| `hdhr_34.4` | `Defy.TV.us2` | 3 |
| `hdhr_34.5` | `365BLK.us2` | 3 |

## Appendix B — Remaining unmapped channels

Last independently enumerated after Phase 2; Phase 3 did not change these 22 channels. Names are tuner labels, not necessarily current network identities.

| Channel | Tuner label |
|---|---|
| 8.2 | WX 8 |
| 8.3 | Crime |
| 11.4 | Outlaw |
| 20.2 | KBOP D2 |
| 20.3 | KBOP D3 |
| 21.3 | KTXA.3 |
| 23.6 | BT2 |
| 23.16 | BT2 |
| 27.6 | FOX WX |
| 29.2 | Hot97 |
| 29.5 | OPEN |
| 39.2 | Exitos |
| 52.2 | QVC365 |
| 52.4 | Crossin |
| 52.6 | KFWD.6 |
| 52.7 | KFWD.7 |
| 52.8 | KFWD.8 |
| 52.17 | ShopLC2 |
| 58.2 | TVDEALS |
| 58.4 | ONTV4U |
| 68.2 | IONPlus |
| 68.7 | QVC365 |

## Appendix C — References and retained artifacts

- US-EPG project: https://github.com/vcicio/US-EPG
- EPGTalk project: https://github.com/acidjesuz/EPGTalk
- Jellyfin Live TV documentation: https://jellyfin.org/docs/general/server/live-tv/
- Installed server OpenAPI: `/api-docs/openapi.json`
- Companion enhanced script: `apply_channel_mappings_v2.py` (the version used in Phase 3).
- Baseline and phase exports, validation logs and journals under `/root/jellyfin-config` remain the primary evidence.

Mermaid diagrams require a Markdown viewer with Mermaid support.

## Appendix D — Custom XMLTV guide and channel artwork

**Implemented:** December 14, 2026. **Status:** Configured and manually verified; unattended execution and artwork persistence remain to be verified.

### D.1 Purpose and design

Channel 8.2 (WX 8) broadcasts continuous DFW skycam views and repeating weather reports. Rather than leave the guide blank, a locally generated XMLTV schedule describes this continuous programming. Six-hour blocks are descriptive placeholders, not an official broadcast schedule. The existing Texas provider remains unchanged.

```mermaid
flowchart LR
    C[TrueNAS weekly cron] --> P[Python generator]
    P --> X[Local custom-guide.xml]
    X --> J[Jellyfin guide refresh every 12 hours]
    T[US-EPG Texas feed] --> J
    L[Custom primary channel image] --> J
    J --> S[Swiftfin and Jellyfin clients]
```

### D.2 Persistent guide storage

Run on the TrueNAS host:

```bash
mkdir -p /mnt/data_pool/applications/Jellyfin/config/custom-epg/logos
chown -R apps:apps /mnt/data_pool/applications/Jellyfin/config/custom-epg
chmod 755 /mnt/data_pool/applications/Jellyfin/config/custom-epg \
    /mnt/data_pool/applications/Jellyfin/config/custom-epg/logos
docker exec ix-jellyfin-jellyfin-1 ls -ld /config/custom-epg /config/custom-epg/logos
```

The existing `/config` bind mount exposes the guide to Jellyfin without another container or web server. Both directories were verified inside the container. The logos directory is reserved for optional artwork storage; the actual image was uploaded through Jellyfin.

### D.3 Generator

Installed as `/root/jellyfin-config/generate_custom_epg.py` (mode 700). The generator uses only Python standard-library modules and atomically replaces the XML file to avoid partial reads during guide refreshes.

```python
#!/usr/bin/env python3
from datetime import datetime, timedelta, timezone
from pathlib import Path
import xml.etree.ElementTree as ET

OUTPUT = Path("/mnt/data_pool/applications/Jellyfin/config/"
              "custom-epg/custom-guide.xml")
CHANNEL_ID = "dfw.weather.8.2.custom"
root = ET.Element("tv", {"generator-info-name": "Chilimac Custom EPG"})
channel = ET.SubElement(root, "channel", id=CHANNEL_ID)
ET.SubElement(channel, "display-name").text = "DFW Weather & Skycams"
ET.SubElement(channel, "display-name").text = "8.2 WX 8"
start = datetime.now(timezone.utc).replace(
    hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
for block in range(60):
    begin = start + timedelta(hours=block * 6)
    end = begin + timedelta(hours=6)
    programme = ET.SubElement(root, "programme", {
        "channel": CHANNEL_ID,
        "start": begin.strftime("%Y%m%d%H%M%S +0000"),
        "stop": end.strftime("%Y%m%d%H%M%S +0000")})
    ET.SubElement(programme, "title", lang="en").text = "Live DFW Weather & Skycams"
    ET.SubElement(programme, "desc", lang="en").text = (
        "Continuous camera views around the Dallas/Fort Worth "
        "Metroplex with recurring local weather reports and forecasts.")
    ET.SubElement(programme, "category", lang="en").text = "Weather"
ET.indent(root, space="    ")
temporary = OUTPUT.with_suffix(".tmp")
ET.ElementTree(root).write(temporary, encoding="utf-8", xml_declaration=True)
temporary.chmod(0o644)
temporary.replace(OUTPUT)
print(f"Generated: {OUTPUT}")
print(f"Channels: {len(root.findall('channel'))}")
print(f"Programmes: {len(root.findall('programme'))}")
print(f"Coverage begins: {start}")
print(f"Coverage ends: {end}")
```

Manual generation and container visibility were verified:

```bash
chmod 700 /root/jellyfin-config/generate_custom_epg.py
/usr/bin/python3 /root/jellyfin-config/generate_custom_epg.py
docker exec ix-jellyfin-jellyfin-1 head -30 /config/custom-epg/custom-guide.xml
```

Expected: one channel, 60 programmes, 15 total days beginning at yesterday's UTC midnight (approximately 13–14 days of future coverage). Initial coverage was December 13–28, 2026, UTC.

### D.4 Jellyfin provider and mapping

In Dashboard → Live TV, add a second XMLTV provider using `/config/custom-epg/custom-guide.xml`. Map only channel 8.2 to **DFW Weather & Skycams**. Refresh Guide.

| Setting | Value |
|---|---|
| Existing Texas provider ID | `ffe16e74a9ea49cc8d7d46e6fd8c0edd` |
| Custom provider ID | `9c8cd559a0984add89ad8f03bed21767` |
| Tuner channel | 8.2 WX 8 |
| XMLTV channel ID | `dfw.weather.8.2.custom` |
| Explicit mappings | 60 Texas + 1 custom |

Pre/post configuration exports are retained in `/root/jellyfin-config/livetv-pre-custom-epg.json` and `livetv-post-custom-epg.json`. Dictionary comparison of the original provider mappings returned:

```text
Original mappings: 60
Current mappings: 60
All original mappings unchanged: True
```

The refreshed guide was verified by the operator. Expected aggregate coverage is 93/114 (81.6%), with 21 unmapped channels; a new full inventory was not run. Appendix B is the historical pre-custom baseline. Channel 8.3 is True Crime Network and remains unmapped because neither evaluated feed yielded a reliable match.

### D.5 Channel artwork

Companion asset: `DFW_Weather_8.2.png`.

![Custom 8.2 channel artwork](DFW_Weather_8.2.png)

In Jellyfin → Live TV → Channels → 8.2 WX 8 → Edit Images, upload the PNG as **Primary**. Installation was confirmed by the operator. No XMLTV icon URL or additional image server is required. Verify artwork after a subsequent guide refresh and in Swiftfin; persistence and client display have not yet been confirmed.

### D.6 Automated maintenance

TrueNAS → System Settings → Advanced → Cron Jobs:

| Setting | Configured schedule / recommended options |
|---|---|
| Description | Jellyfin Custom EPG Generation |
| Command | `/usr/bin/python3 /root/jellyfin-config/generate_custom_epg.py` |
| User | root |
| Schedule | Sunday midnight, TrueNAS local time |
| Hide standard output / error | Yes / No |
| Enabled | Yes |

Cron job creation was confirmed by the operator; individual UI settings and Run Now output were not independently captured. Weekly generation provides overlapping coverage; the existing 12-hour Jellyfin guide refresh imports the updated file. No separate Jellyfin refresh automation is necessary.

After the first scheduled execution, verify the file modification time and last programme end time, and confirm the guide remains populated. Retain a backup of the generator and PNG; persistence of `/root/jellyfin-config` across TrueNAS upgrades has not been tested.

### D.7 Recovery and extension

If the guide expires, rerun the generator and refresh Jellyfin. To roll back, remove only the custom XMLTV provider and optionally remove the custom primary image and disable its cron job. Preserve the Texas provider and its 60 mappings. Additional continuous-broadcast channels can be added to this generator with unique XMLTV IDs and explicit mappings; channels with variable programming should use a reliable schedule source instead.
