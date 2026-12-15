[![GitHub Release][releases-shield]][releases]
[![Maintainer][maintainer-shield]][maintainer]
[![HACS Default][marketplace-shield]][marketplace-url]
[![GitHub Downloads][downloads]][downloads]

<img src="images/icon@2x.png" alt="RNV Logo" width="150"/>

> 🌟 This project was featured in the [official RNV Open Data Showroom (German only)](https://www.opendata-oepnv.de/ht/de/organisation/verkehrsunternehmen/rnv/openrnv/showroom?tx_news_pi1%5Baction%5D=detail&tx_news_pi1%5Bcontroller%5D=News&tx_news_pi1%5Bnews%5D=263&cHash=1e606984b7e9cb70c1d085f53b2b11f4).

# Home Assistant Rhein-Neckar-Verkehr (RNV) Integration

This custom integration, available in the **Home Assistant Marketplace**, adds support for real-time public transport departures from **Rhein-Neckar-Verkehr (RNV)** to Home Assistant, using the official [RNV OpenData GraphQL API](https://www.opendata-oepnv.de/ht/de/organisation/verkehrsunternehmen/rnv/openrnv/start).

It allows you to monitor upcoming departures for RNV stations, with optional filtering by **platform**, **line** and **destination**.  
Each configured station is represented as a device with separate entities for the **next three departures**. Optionally, a **departure list** sensor can be added that contains many upcoming departures in one entity (see [Sensors](#sensors)).

Departures are based on realtime data: a delayed bus or tram stays in the sensors until it actually departs, not just until its scheduled time.

If you find this integration useful, I’d really appreciate a ⭐️. It helps others discover it!

**Why should you use this integration instead of the more general integration [HA-Departures](https://github.com/alex-jung/ha-departures)?** See the discussion in pinned [Issue #9](https://github.com/mirko-sommer/homeassistant-rnv/issues/9). 

## Obtain API Credentials

To use this integration, you need access credentials for the RNV Open Data API.  
You can request access via the official platform here, we need the credentials for "GraphQL":  
[RNV API Access Request](https://www.opendata-oepnv.de/ht/de/organisation/verkehrsunternehmen/rnv/openrnv/api)

> Note: Approval may take a few days. Make sure to include a brief description of your use case (e.g., "For a Home Assistant integration to display upcoming public transport departures."). If you do not receive feedback within a few days, sending an email to [opendata@rnv-online.de](mailto:opendata@rnv-online.de) may help expedite the process.

Once approved, you will receive the following credentials:

- **`tenantID`**
- **`clientID`** 
- **`clientSecret`** 
- **`resource`**

You will need to enter all of these values during setup of the integration in Home Assistant.


## Installation
[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=mirko-sommer&repository=homeassistant-rnv&category=integration)

This integration is available in the **Home Assistant Marketplace** (built into Home Assistant since 2026.11, replacing HACS).

1. Go to **Settings → Marketplace**.
2. Search for **RNV** and select the integration.
3. Click **Install**. The setup flow opens automatically afterwards (restart Home Assistant if prompted).

> **Home Assistant older than 2026.11?** Install the integration via [HACS](https://hacs.xyz/) instead: in HACS search for **RNV** and install it from the default list. When you update to 2026.11 or newer, HACS is migrated to the Marketplace automatically and the integration stays installed.

## Configuration

After installation, add the integration to Home Assistant (Requesting the first access token may take a while):

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=rnv)

Or manually:

1. Go to **Settings → Devices & Services → + Add Integration**  
2. Search for **RNV**  
3. Follow the setup flow  
4. Enter the API credentials you obtained as described above


### Options

You can customize the integration after setup by managing stations through the options flow:

1. Go to **Settings → Devices & Services**.
2. Find **RNV Public Transport** and click the **cog (⚙️) icon** to open Options.

Inside the options menu, you can:

#### **Add a station:**  
Enter the station ID and optionally specify platform and line to monitor.  
The station ID (hafasId) can be found in a json file [here](https://www.opendata-oepnv.de/ht/de/organisation/verkehrsunternehmen/rnv/openrnv/datensaetze?id=1405&tx_vrrkit_view[dataset_name]=haltestellendaten-rnv&tx_vrrkit_view[action]=details&tx_vrrkit_view[controller]=View).

| Field        | Type   | Description                                      | Required | Default |
|--------------|--------|-------------------------------------------------|----------|---------|
| `station_id` | | Dropdown to select the station (e.g. "Abendakademie (ID: 2447)"). | Yes      | —       |
| `platform`   | string | Optional platform number (e.g. "A", "B", ...). | No       | (empty) |
| `line`       | string | Optional specific line to monitor at the station (e.g. "33", "24", ...). | No       | (empty) |
| `destination_filter` | string | Optional parameter to filter destinations | No | (empty, filtering nothing) |

After selecting the station, a second page lets you enable the optional **departure list** sensor for this station:

| Field        | Type   | Description                                      | Required | Default |
|--------------|--------|-------------------------------------------------|----------|---------|
| `departure_list` | boolean | Create a sensor with the upcoming departures as a list (see [Departure list sensor](#departure-list-sensor-optional)). | No | off |
| `departure_list_size` | integer | Number of departures in the list (1–50). Only used if the departure list sensor is enabled. | No | 25 |

> ⚠️ **The departure list is expensive for the RNV API.** The API returns at most 50 journeys per request for the whole station. To fill the list, the integration may need up to 5 requests per minute instead of 1, especially at busy stations or with line, platform or destination filters. At busy stations, especially with filters, even these requests may not be enough, so the list can contain fewer departures than configured. Only enable it if you need it, and keep the number of departures as low as possible.

The settings of a station cannot be edited later. To change them, remove the station and add it again.

##### **Destination Filter:**  
The destination filter needs to be a regular expression, in the simplest case just the name of the destination. This can be `Bismarckplatz` for example. You can choose more complex rules such as filtering out destinations `^((?!Bismarckplatz).)*$`, which might be beneficial depending on your needs.

##### **Tram Vehicle Info:**
The vehicle info is provided based on this website and the vehicle ID provided by the RNV API: [https://www.tram-info.de/wagenp/rnv_a.php](https://www.tram-info.de/wagenp/rnv_a.php)

Currently additional information about the vehicle are only available for trams.

#### **Remove a station:**  
Select a station from your saved list to remove it (this also deletes associated devices).

#### **Save and exit:**  
Apply your changes and close the options menu.

## Sensors

Each configured station (with its platform, line and destination filter) is a device with the following entities.

### Next, second and third departure

The state is the departure time (realtime if available, otherwise scheduled). A departure stays in these sensors until 15 seconds after its realtime departure time, so delayed departures are still shown after their scheduled time has passed.

Attributes:

| Attribute | Description |
|-----------|-------------|
| `hafas_id`, `global_id`, `station_name`, `location` | Station information |
| `label` | Line (e.g. "5", "26") |
| `platform` | Platform (e.g. "A", "B") |
| `destination` | Final destination of the journey |
| `next_stop` | Next stop after this station, useful to tell the direction |
| `planned_time`, `realtime_time` | Scheduled and realtime departure (ISO, UTC) |
| `realtime_time_local` | Departure time in local time (HH:MM) |
| `time_until_departure` | e.g. "5 min", "sofort"/"now", or the time if 60 minutes or more away |
| `cancelled` | `true` if the departure is cancelled ("entfällt"/"cancelled" in `time_until_departure`) |
| `load_ratio`, `load_type` | Expected occupancy |
| `vehicle`, `vehicle_info` | Vehicle number and, for trams, additional vehicle information |
| `destination_filter` | The configured destination filter, if any |

### Departure list sensor (optional)

If enabled for a station (see [Add a station](#add-a-station)), an additional **Departures** sensor is created:

- **State:** number of departures in the list.
- **Attributes:** the station information (`hafas_id`, `global_id`, `station_name`, `location`) and `departures`, a list of the upcoming departures. Each entry has the same departure attributes as the sensors above (`label`, `platform`, `destination`, `next_stop`, `time_until_departure`, …).

The list is meant for cards that show or filter many departures, e.g. a markdown card (see [example below](#example-departure-list-card)) or [flex-table-card](https://github.com/custom-cards/flex-table-card). The `departures` attribute is not stored in the recorder history, so it does not grow your database.

## Re-Authentication (update API credentials)

If your API key has already expired, Home Assistant will automatically start the re-authentication flow.

If you obtain a new API key before the old one expires you can update it proactively:

1. Go to **Settings → Devices & Services**.
2. Find **RNV Public Transport** and click the **⋮ (three dots)** menu.
3. Choose **Reconfigure**.
4. Enter your new `tenantID`, `clientID`, `clientSecret` and `resource`, then click **Save**.

Notes:
- **Stations preserved:** Reconfiguring only updates the integration credentials. Your configured stations and options are preserved.
- **Reload & delay:** After a successful update the integration reloads; it may take a few minutes for sensors to refresh and show realtime data.
- **Invalid credentials:** If you enter incorrect credentials the flow will show an error.


## Examples
Below are two examples showing upcoming RNV public transport departures in Home Assistant:

<img src="images/example_departures.png" alt="Example Departures" width="200"/> <img src="images/example_betriebshof.png" alt="Example Sensor Betriebshof" width="250"/>

## Example Usages
### Example Frontend Card
Using the markdown card in Home Assistant an overview like this can be generated:

<img src="images/markdown.png" alt="Frontend Markdown Card" width="300"/>

Use this code to replicate the card in Home Assistant. You only have to change the heading and your RNV sensor names:

<details>
<summary>Click here to see the markdown card code</summary>

```yaml
type: markdown
content: |
  <h3>🚏 Departures</h3>

  {% set sensors = [
    'sensor.rnv_station_XXXX_next_departure',
    'sensor.rnv_station_XXXX_second_departure',
    'sensor.rnv_station_XXXX_third_departure'
  ] %}

  <table border="1" width="100%" cellspacing="0" cellpadding="4">
    <tr>
      <th align="center">Line</th>
      <th align="center">Destination</th>
      <th align="center">Departure</th>
      <th align="center">Platform</th>
      <th align="center">Load</th>
    </tr>
    {%- for s in sensors %}
      {%- set state = states[s] %}
      {%- if state %}
        <tr>
          <td align="center">{{ state.attributes.label | default('-') }}</td>
          <td align="center">
            {%- set dest = state.attributes.destination | default(None) %}
            {{ (dest[:12] ~ ("…" if dest|length > 15 else "")) if dest else '-' }}
          </td>
          <td align="center">
            {%- set t_depart = state.attributes.time_until_departure | default(None) %}
            {%- if t_depart %}
              {{ t_depart }}
            {%- else %}
              {%- set t_local = state.attributes.realtime_time_local | default(None) %}
              {%- set t_remote = state.attributes.realtime_time | default(state.attributes.planned_time) %}
              {{ (t_local or (t_remote | as_timestamp | timestamp_custom('%H:%M'))) if (t_local or t_remote) else '-' }}
            {%- endif %}
          </td>
          <td align="center">{{ state.attributes.platform | default('-') }}</td>
          <td align="center">{{ state.attributes.load_ratio | default('-') }}</td>
        </tr>
      {%- else %}
        <tr>
          <td colspan="5" align="center">No data available</td>
        </tr>
      {%- endif %}
    {%- endfor %}
  </table>
```

</details>

### Example Departure List Card
With the [departure list sensor](#departure-list-sensor-optional) enabled, a markdown card can show and filter many departures at once. This example shows trams and buses leaving within the next 60 minutes whose next stop is Bismarckplatz. Change the sensor name and the filters to your needs:

<details>
<summary>Click here to see the markdown card code</summary>

```yaml
type: markdown
content: |
  <h3>🚏 Departures towards Bismarckplatz</h3>

  {% set departures = state_attr('sensor.rnv_station_XXXX_departures', 'departures') or [] %}
  {% set limit = (now() + timedelta(minutes=60)) | as_timestamp %}

  <table border="1" width="100%" cellspacing="0" cellpadding="4">
    <tr>
      <th align="center">Line</th>
      <th align="center">Destination</th>
      <th align="center">Departure</th>
      <th align="center">Platform</th>
    </tr>
    {%- for d in departures
         if d.next_stop == 'Bismarckplatz'
         and ((d.realtime_time or d.planned_time) | as_timestamp) < limit %}
      <tr>
        <td align="center">{{ d.label }}</td>
        <td align="center">{{ d.destination }}</td>
        <td align="center">{{ d.time_until_departure }}</td>
        <td align="center">{{ d.platform }}</td>
      </tr>
    {%- else %}
      <tr>
        <td colspan="4" align="center">No matching departures</td>
      </tr>
    {%- endfor %}
  </table>
```

</details>

### Awtrix: RNV Monitor (with timebased and direction based Filter)

This automation integrates the next tram departure towards **Heidelberg/Bismarckplatz** as an app into the Awtrix loop. The display logic dynamically filters based on the time of day:

* **Before 8:00 AM:** Only **Line 21** is displayed.
* **From 8:00 AM:** Both **Line 5 and Line 21** are considered (showing whichever arrives first).

The appropriate icon is assigned automatically (ID `72319` for Line 21, ID `72318` for Line 5 can be found here: https://developer.lametric.com/icons). Note that you need to download the icons in awtrix first before this is working. If no matching tram is scheduled, the app is automatically hidden from the loop.

<details>
<summary>Click here to see the Awtrix automation code</summary>

```yaml
alias: "Awtrix: RNV Monitor"
description: "Shows next tram. Before 8 AM only Line 21, from 8 AM also Line 5."
mode: restart
triggers:
  # 1. Update on schedule change
  - trigger: state
    entity_id:
      - sensor.rnv_station_515_next_departure
      - sensor.rnv_station_515_second_departure
      - sensor.rnv_station_515_third_departure
  # 2. Update every minute (keeps 'min' display current and toggles logic at 8:00)
  - trigger: time_pattern
    minutes: "/1"

actions:
  - action: mqtt.publish
    data:
      topic: awtrix/custom/rnv
      retain: true
      payload: >-
        {# --- CONFIGURATION --- #}
        {% set candidates = [
          states.sensor.rnv_station_515_next_departure,
          states.sensor.rnv_station_515_second_departure,
          states.sensor.rnv_station_515_third_departure
        ] %}
        
        {# Current hour for logic #}
        {% set current_hour = now().hour %}
        
        {% set ns = namespace(found=false, time='?', icon='') %}
        
        {# --- SEARCH LOOP --- #}
        {% for tram in candidates %}
          {# Only continue if nothing found yet and sensor is valid #}
          {% if not ns.found and tram is defined and tram.state != 'unavailable' %}
            
            {% set line = tram.attributes.label | string %}
            {% set dest = tram.attributes.destination | default('', true) %}
            
            {# 1. DIRECTION CHECK (Always valid) #}
            {% if 'Heidelberg' in dest or 'Bismarckplatz' in dest %}
              
              {# 2. LINE CHECK (Dependent on time) #}
              {% set line_match = false %}
              
              {# Before 8 AM: Only Line 21 #}
              {% if current_hour < 8 %}
                {% if line == '21' %}
                  {% set line_match = true %}
                {% endif %}
              
              {# From 8 AM: Line 21 OR Line 5 #}
              {% else %}
                {% if line == '21' or line == '5' %}
                  {% set line_match = true %}
                {% endif %}
              {% endif %}
              
              {# 3. PROCESS MATCH #}
              {% if line_match %}
                {% set ns.found = true %}
                {% set ns.time = tram.attributes.time_until_departure %}
                
                {# Icon Assignment #}
                {% if line == '5' %}
                  {% set ns.icon = '72318' %}
                {% elif line == '21' %}
                   {% set ns.icon = '72319' %}
                {% else %}
                   {% set ns.icon = '5347' %} {# Fallback, should not happen #}
                {% endif %}
                
              {% endif %}
            {% endif %}
          {% endif %}
        {% endfor %}
        
        {# --- OUTPUT --- #}
        {% if ns.found %}
          {
            "text": "{{ ns.time }}", 
            "icon": "{{ ns.icon }}",
            "color": [255, 165, 0],
            "pushIcon": 0,
            "duration": 15
          }
        {% else %}
          {# No matching tram found (or wrong direction/line) -> Hide #}
          ""
        {% endif %}
```

</details>

<img src="images/awtrix_example.gif" alt="RNV Awtrix" width="300"/>

## Data Attribution

This integration includes station data ([stations.json](./custom_components/rnv/data/stations.json)) provided by **Rhein-Neckar-Verkehr GmbH (RNV)** under the [Data licence Germany – attribution – Version 2.0 (dl-de/by-2-0)](http://www.govdata.de/dl-de/by-2-0).

**Source dataset:** [RNV Station Data (haltestellendaten-rnv)](https://www.opendata-oepnv.de/ht/de/organisation/verkehrsunternehmen/rnv/openrnv/datensaetze?id=1405&tx_vrrkit_view[dataset_name]=haltestellendaten-rnv&tx_vrrkit_view[action]=details&tx_vrrkit_view[controller]=View)

## License

This project is licensed under the [MIT License](./LICENSE),  
based on the official [RNV OpenData Python Client](https://github.com/Rhein-Neckar-Verkehr/data-hub-python-client).

> **Disclaimer:** This project is an independent community integration and is not affiliated with or endorsed by Rhein-Neckar-Verkehr GmbH (RNV).

[releases-shield]: https://img.shields.io/github/release/mirko-sommer/homeassistant-rnv.svg?style=for-the-badge
[releases]: https://github.com/mirko-sommer/homeassistant-rnv/releases

[maintainer-shield]: https://img.shields.io/badge/maintainer-mirko--sommer-blue.svg?style=for-the-badge
[maintainer]: https://github.com/mirko-sommer

[marketplace-shield]: https://img.shields.io/badge/HACS-Default-orange.svg?style=for-the-badge
[marketplace-url]: https://my.home-assistant.io/redirect/hacs_repository/?owner=mirko-sommer&repository=homeassistant-rnv&category=integration

[downloads]: https://img.shields.io/github/downloads/mirko-sommer/homeassistant-rnv/total?style=for-the-badge
