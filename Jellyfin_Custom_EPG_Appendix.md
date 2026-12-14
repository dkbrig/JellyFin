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
