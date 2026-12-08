"""The helper's jobs as the runner starts them (runner/scheduler.py; the owner, 21.10.2026: off GitHub,
the Tower first, then the Mac mini). Each job: its script and arguments, and when it is due:

- `watch`: [(Open-Meteo's open-data model, the hours its runs come at)]: as soon as a newer complete run
  is there (latest.json; the makers' release or a little after), `delay` hours after it at the earliest
  (a source we don't read from that bucket, e.g. ECMWF's own wave files 2 hours later);
- `every`: minutes between runs, for jobs built from our own published sets (the mixes, the places'
  files) or sources without a run record here.
- `inputs`: our map sets a job is made from (tiles/<set>/index.json), or a source's URL whose answer changes with each
  new run (MEPS's description, its creation time): due as soon as one of them has changed since the job last started,
  `min_gap` minutes after that start at the earliest; `every` stays the latest (the owner, 22.10.2026, "D": the mixes
  waited for their hour while a new model run sat there; chance of rain on each new MEPS run).

`heavy`: a big job (several GB of memory, long): at most a few at once. `needs`: environment variables it
can't run without (skipped while missing). `live_needs`: variables it runs without but mustn't go live without
(the blend leaves HARM-NL out without KNMI_API_KEY): while missing it runs in shadow only and stays off the
heartbeat's live list, so GitHub keeps publishing it. The same cadences as the GitHub workflows (21.10.2026).

`mem_mb`: the least memory (MB) it is planned at, its limit 1.3 times that at least, while its own runs' peaks say less
(a change of shape its old peaks don't know: ECMWF on several processes, 23.10.2026).

`priority` (the owner, 21.10.2026: in the 00Z/12Z peaks the models riders look at first go first): 1 what a
rider opens first (the spots' forecasts and their inputs, the Mix, the Baltic's fine models, the rain now),
2 the other maps, 3 what can wait an hour (the far world, the seas, the ensembles, the air). Due jobs start
in that order; a 3 starts only while a slot stays free for a 1 or 2.

`tiny` (the owner, 25.10.2026: Kolka's station read every 2 minutes): a job of seconds and a few MB, a station read. It
takes no slot and waits for nothing but real memory (in the 00Z/12Z peaks every slot is busy for an hour: a station
would stop), planned at `mem_mb`. Its runs stay out of the runs' record (_runs.jsonl: the panel reads its last lines,
hundreds of station reads a day would push the models' runs out) and the runner's log says only its failures.

`mac` (the owner, 26.10.2026: "if we do not have free resources on Tower we have to use mac mini. This fast updated jobs
is important to release in time"; "Agree about B"): made on the Mac mini (runner/mac_fast.py, on its efficiency cores,
development first), the Tower its backup: the Tower runs it only when the Mac's beat (runner/mac.json) is over 10
minutes old, or the Mac hasn't finished it well, live, within its interval and 10 minutes.
"""
from dataclasses import dataclass, field


@dataclass
class Job:
    name: str
    args: list
    watch: list = field(default_factory=list)
    every: int = 0
    delay: float = 0
    heavy: bool = False
    needs: list = field(default_factory=list)
    live_needs: list = field(default_factory=list)
    inputs: list = field(default_factory=list)
    min_gap: int = 0
    timeout: int = 150
    priority: int = 2
    mem_mb: int = 0
    tiny: bool = False
    mac: bool = False
    # Plans its whole peak for its whole run (no shape discount, its quiet minutes not lent to new jobs): a job whose
    # peaks come back block after block (the owner, 01.12.2026: the waves, 31-35 GB planned at 11.9, killed out of memory).
    peak: bool = False


COPERNICUS = ["COPERNICUSMARINE_SERVICE_USERNAME", "COPERNICUSMARINE_SERVICE_PASSWORD"]
# HARM-NL comes from KNMI's own API with a key (knmi.py; GitHub's secret). The Tower ran its jobs without it from
# 21.10 to 22.10.2026, each "Nothing new" in a minute, and the blend left HARM-NL out (the owner, 22.10.2026).
KNMI = ["KNMI_API_KEY"]
# The mixes' inputs, as their scripts list them (mix_tiles.py MODELS, weather_mix.py EUROPE and WORLD): kept by hand.
MIX_INPUTS = ["wrf-tarifa", "metnordic-1km", "dini", "harm-fi", "arome", "icon-d2", "icon-ch1", "harm-nl", "icon-2i", "aladin",
              "ukmo", "icon-ch2", "arome25", "knmi-eu", "icon-eu", "ecmwf", "gfs"]
WEATHER_EUROPE_INPUTS = ["metnordic-1km-wx", "dini-wx", "arome-wx", "icon-d2-wx", "icon-ch1-wx", "harm-nl-wx", "icon-2i-wx",
                         "ukmo", "icon-ch2", "arome25", "knmi-eu", "icon-eu-wx"]
WEATHER_WORLD_INPUTS = ["icon-eu-wx", "ecmwf", "gfs", "icon", "gdps"]
# MEPS's newest run at MET Norway (rain_chance.py SOURCE): its description's "history" has the file's creation time,
# new each hourly run.
MEPS_LATEST = "https://thredds.met.no/thredds/dodsC/mepslatest/meps_lagged_6_h_latest_2_5km_latest.nc.das"
# MET Nordic's newest run at MET Norway (metnordic_tiles.py and regional_tiles.py read it there): its description's
# "history" has the file's creation time, new each hourly run (the owner, 26.10.2026: "start the MET Nordic and regional
# blend jobs on MET Norway's own newest run instead of Open-Meteo's copy": Open-Meteo's metno_nordic_pp stood at 04Z
# from 04:29 to past 08:38 UTC while MET Norway had 08Z, "MET Nordic late 3.5 h"). A failed read keeps the last
# fingerprint (no start on an outage's error page).
METNORDIC_LATEST = "https://thredds.met.no/thredds/dodsC/metpplatest/met_forecast_1_0km_nordic_latest.nc.das"
# The run an input's job makes, recorded as it starts like a watched model's (the ops panel joins a run to its source
# run by it; the owner, 26.10.2026: "Auto regional wind not running?", the blends ran hourly but drew no bars since they
# left watch for the input): the input, Open-Meteo's name for the model and where its newest run's time is (OPeNDAP).
INPUT_RUNS = {METNORDIC_LATEST: ("metno_nordic_pp", METNORDIC_LATEST.removesuffix(".das") + ".ascii?forecast_reference_time")}
# The models regional_tiles.py makes besides MET Nordic: its --only name and Open-Meteo's open-data model (when each
# run is complete there).
REGIONAL_MODELS = [("icon-d2", "dwd_icon_d2"), ("dini", "dmi_harmonie_arome_europe"), ("harm-nl", "knmi_harmonie_arome_netherlands"),
                   ("arome", "meteofrance_arome_france_hd"), ("icon-ch1", "meteoswiss_icon_ch1"), ("icon-2i", "italia_meteo_arpae_icon_2i")]

JOBS = [
    # The world's models (world.yml).
    # GFS, GDPS and ICON-EU come from their makers (NOAA, Environment Canada, DWD), not the watched Open-Meteo copy: an
    # hourly look too (every=60; 23.10.2026: GFS 12Z out at NOAA, Open-Meteo's copy stuck, riders on 06Z).
    Job("world-gfs", ["world_tiles.py", "gfs"], watch=[("ncep_gfs025", 6)], every=60),
    # Three processes (the owner, 23.10.2026: "ECMWF on more workers"; 77 min at home against GitHub's ~40): 9 hours in
    # 143 s against 305 with the sampler's copy gone, 7.9 GB for the container (measured at home).
    Job("world-ecmwf", ["world_tiles.py", "ecmwf", "--workers", "3"], watch=[("ecmwf_ifs", 6)], heavy=True, mem_mb=9000),
    # every=60 (8.12.2026): Open-Meteo's ICON copies (dwd_icon, dwd_icon_eu, dwd_icon_d2) stopped on 30.11.2026, so
    # their watches never fire; the jobs read DWD's own v1 files when that copy is old.
    Job("world-icon", ["world_tiles.py", "icon"], watch=[("dwd_icon", 6)], every=60, priority=3),
    Job("world-gdps", ["world_tiles.py", "gdps"], watch=[("cmc_gem_gdps_15km", 12)], every=60, priority=3),
    # The Met Office's global 10 km (the owner, 1.11.2026), its 00/12 UTC runs from the open data.
    Job("world-ukmo-global", ["world_tiles.py", "ukmo-global"], watch=[("ukmo_global_deterministic_10km", 12)], priority=3),
    Job("icon-eu", ["iconeu_tiles.py"], watch=[("dwd_icon_eu", 3)], every=60, heavy=True, priority=1),
    # ECMWF's own wave files: the 0.25° (28 km) about 1 h 15 after Open-Meteo's copy of the run, the 0.1° (9 km) about 2 h
    # after those (24.10.2026 12Z: 18:19, 19:34, 21:34). At the 0.25°, then a look every 30 min: the script makes the run
    # again from the 0.1° when they come, else ends in a minute (the owner, 25.10.2026: "publish the 28 km waves as soon
    # as they're out, then replace them with the 9 km ones"; the 2.5 h before fitted neither, riders had 28 km only).
    Job("ecmwf-waves", ["waves_tiles.py", "ecmwf"], watch=[("ecmwf_wam", 12)], delay=1.25, every=30, priority=3),
    Job("ewam", ["waves_tiles.py", "ewam"], watch=[("dwd_ewam", 12)], priority=3),
    # ECMWF's wind at 700 hPa (the owner, 4.11.2026: "Long forecast rain not moving"): the rain map's motion past
    # ICON-EU's 5 days. From ECMWF's own files (later than Open-Meteo's copy, as the waves'): a look every 30 min.
    Job("ecmwf-steer", ["ecmwf_steer.py"], watch=[("ecmwf_ifs", 12)], delay=1.25, every=30, priority=3),
    # Europe's models from Open-Meteo's open data (bucket.yml, ukmo.yml).
    Job("bucket-icon-ch2", ["bucket_tiles.py", "icon-ch2"], watch=[("meteoswiss_icon_ch2", 6)]),
    Job("bucket-knmi-eu", ["bucket_tiles.py", "knmi-eu"], watch=[("knmi_harmonie_arome_europe", 1)]),
    Job("bucket-arome25", ["bucket_tiles.py", "arome25"], watch=[("meteofrance_arome_france0025", 3)]),
    Job("ukmo", ["ukmo_tiles.py"], watch=[("ukmo_uk_deterministic_2km", 3)]),
    # The regional models (regional.yml, nordic.yml): the MET Nordic blend (all seven models read at once: heavy) on
    # each new MET Nordic run, and each model's own set as a small job of its own on that model's new run, whatever
    # hour it comes (the owner, 21.10.2026: one job watching MET Nordic only left ICON-D2's 12Z waiting 58 min; "B":
    # ICON-D2's own set alone is ~1-3 GB, not the 9.5-11 GB whole). Each makes only what's new, in shadow mode too
    # (regional_tiles.py keeps the shadow's own record in /stats/shadow).
    Job("regional-wind", ["regional_tiles.py", "--set", "wind", "--blend"], inputs=[METNORDIC_LATEST], every=60, min_gap=20, heavy=True, priority=1,
        live_needs=KNMI),
    Job("regional-weather", ["regional_tiles.py", "--set", "weather", "--blend"], inputs=[METNORDIC_LATEST], every=60, min_gap=20, heavy=True,
        live_needs=KNMI),
    # A look every 30 min too (as GFS's every=60): these read the maker's own files, whose listing can lag Open-Meteo's copy
    # that starts them; the job then saw the run before, "published already", and the run was lost (the owner, 20.11.2026,
    # "Look into why DINI's 06Z run was late": DINI 17.11 06Z, AROME 6 runs in 14 days).
    *[Job(f"regional-{name}", ["regional_tiles.py", "--set", "wind", "--only", name], watch=[(model, 1)], every=30, priority=1,
          needs=KNMI if name == "harm-nl" else []) for name, model in REGIONAL_MODELS],
    *[Job(f"regional-{name}-wx", ["regional_tiles.py", "--set", "weather", "--only", name], watch=[(model, 1)], every=30,
          needs=KNMI if name == "harm-nl" else []) for name, model in REGIONAL_MODELS],
    Job("harm-fi", ["harmfi_tiles.py"], every=180),
    Job("aladin", ["aladin_tiles.py"], every=360),
    Job("nordic-1km", ["metnordic_tiles.py"], inputs=[METNORDIC_LATEST], every=60, min_gap=20, priority=1),
    Job("nordic-1km-wx", ["metnordic_tiles.py", "--set", "weather"], inputs=[METNORDIC_LATEST], every=60, min_gap=20),
    # Built from our published sets.
    # On a new input, at most every 20 / 30 minutes (the Mix makes each hour once; the weather mixes' own EVERY is
    # 30 min); every 60 minutes at the latest. The world mix keeps its hourly look: mix_world.py waits 5 h between runs.
    Job("mix", ["mix_tiles.py"], every=60, heavy=True, priority=1, inputs=MIX_INPUTS, min_gap=20),
    Job("mix-world", ["mix_world.py"], every=60),
    # Hourly (the owner, 22.10.2026, "option B"): each run remakes about a day of hours, the rest kept while under 3 h.
    Job("weather-mix-europe", ["weather_mix.py", "europe"], every=60, heavy=True, timeout=240,
        inputs=WEATHER_EUROPE_INPUTS, min_gap=30),
    Job("weather-mix-world", ["weather_mix.py", "world"], every=60, heavy=True, timeout=240, priority=3,
        inputs=WEATHER_WORLD_INPUTS, min_gap=30),
    Job("series", ["series_tiles.py"], every=30, priority=1),
    Job("spot-points", ["spot_points.py"], every=30, priority=1),
    # The spots' short runs and ensembles.
    Job("gfs013", ["gfs013_points.py"], watch=[("ncep_gfs013", 6)], priority=1),
    Job("ecmwf-short", ["ecmwf_short_points.py"], watch=[("ecmwf_ifs", 6)], priority=1),
    Job("icon-eu-short", ["iconeu_short_points.py"], watch=[("dwd_icon_eu", 3)], every=60, priority=1),
    # every=30: ENS's last step (360 h, what ens_points.py waits for) comes out after HRES's, some evenings after the 1.5 h
    # (27.10.2026 19:54 UTC: 12Z not complete, "00Z already published", the 12Z run marked seen and never made; the spots
    # kept the 00Z all day and went late at 20 h, the owner 28.10.2026: "Ensemble at the spots some problem?"). Due again
    # every 30 minutes, the script exits in a minute until the new run is complete.
    Job("ens", ["ens_points.py"], watch=[("ecmwf_ifs", 12)], delay=1.5, every=30, heavy=True, priority=3),
    # Rain, air, seas.
    # On each new MEPS run (hourly; the owner, 22.10.2026: "make chance of rain hourly at home, on each new MEPS
    # run"; ICON-EU-EPS under it every 6 h comes with them), every 3 h at the latest.
    Job("chance", ["chance_tiles.py"], every=180, inputs=[MEPS_LATEST], min_gap=30),
    # MEPS's own clouds in layers (meps_clouds.py; the owner, 01.11.2026: "I think we should go for MEPS on full ... not
    # limit it", "Yes, Tower job"): the newest run whose 67 hours are all written (every 3 h), all of them, ~180 MB; looked
    # at on each new MEPS listing, a minute when it's published already. xarray comes with copernicusmarine.
    Job("meps-cloud", ["meps_clouds.py"], every=180, inputs=[MEPS_LATEST], min_gap=30),
    Job("rain-now", ["rain_now.py"], every=60, priority=1, mac=True),
    Job("air", ["air_points.py"], every=180, priority=3),
    Job("sea", ["water_composite.py"], every=720, heavy=True, needs=COPERNICUS, priority=3),
    # The Baltic's water map from NEMO-EST (twice a day; Copernicus's coasts and sea ice beside it, Copernicus alone when
    # the agency is behind), the spots' water level and temperature (water_home.py: nemo.py as update.yml runs it; the
    # owner, 22.10.2026). A look every 30 min costs one listing at the agency when nothing is new.
    Job("water", ["water_home.py"], every=30, live_needs=COPERNICUS),
    # One worker at home (22.10.2026: three peaked at 10.5 GB, killed out of memory; then it waited for 14 GB free).
    Job("waves", ["waves_composite.py", "--workers", "1"], every=720, heavy=True, needs=COPERNICUS, priority=3, peak=True),
    # The world's swell apart (Copernicus' global waves: ~20 min, ~650 MB a run; the owner, 17.11.2026: "Yes, world swell").
    Job("swell-world", ["swell_world.py"], every=720, heavy=True, needs=COPERNICUS, priority=3),
    Job("sea-world", ["sea_world.py"], every=1440, heavy=True, needs=COPERNICUS, timeout=240, priority=3),
    # Stations read at home (station-history's homeStationRows): Kolka from meteo.kolka.lv's two pictures with the NAS's
    # kolka.py (the owner, 25.10.2026: "Go with plan A", "Make station live already"). Its pictures change every minute
    # or two; the collect takes the newest each 5 minutes, so every 5 here too (every 2 until 8.11.2026, the owner: R2
    # writes held under 2M a month).
    Job("kolka", ["stations/kolka_home.py"], every=5, timeout=3, priority=1, mem_mb=200, tiny=True, mac=True),
    # OPERA's radar composite as GeoTIFF where EUMETNET publishes only the HDF5 (the owner, 26.10.2026: "lets make B";
    # from 00:25 UTC that day their GeoTIFFs stopped, and with them our radar, the rain alerts and the nowcast): every
    # 3 minutes the last hour's images without theirs, a few seconds each; nothing to do while theirs are there.
    Job("opera", ["opera_tiff.py", "--minutes", "60"], every=3, timeout=10, priority=1, mem_mb=900, tiny=True, mac=True),
    # Estonia's two radars onto OPERA's grid (estonia_radar.py; the owner, 31.10.2026: "Build it now"): the radar Worker
    # takes the stronger of OPERA and these, so Riga's rain stays when OPERA loses Estonia (30.10) and Latvia is off. A new
    # composite every 5 minutes, about a second each; every 2 so it's in before the Worker makes that image's tiles.
    Job("estonia-radar", ["estonia_radar.py"], every=2, timeout=5, priority=1, mem_mb=300, tiny=True, mac=True),
    # MET Norway's composite over Norway and Finland onto OPERA's grid (metno_radar.py; the owner, 02.11.2026,
    # "Norway+Finland only"): the radar Worker waits for each image's (until 9 minutes after it) and takes it there. Theirs
    # come ~6 minutes after their time, OPERA's ~5, so every minute; ~10 s each.
    Job("metno-radar", ["metno_radar.py"], every=1, timeout=3, priority=1, mem_mb=400, tiny=True, mac=True),
    # Estonia's stations' present weather kept for the radar's reality check (estonia_obs.py; the owner, 31.10.2026:
    # "Estonian feed is open, write it. make next"): the feed shows only its newest (every ~20 min), kept on the Mac.
    Job("estonia-obs", ["estonia_obs.py"], every=10, timeout=2, priority=2, mem_mb=100, tiny=True, mac=True),
    # update.yml's last riders' parts (the owner, 26.10.2026: "move the satellite clouds, the ALADIN spots file and the
    # gauges file from GitHub's update.yml to the Tower, shadow first, then live"): the rain map's satellite clouds
    # (EUMETSAT's every 15 minutes, made 30 minutes after; GitHub looked every 15), ALADIN's spots (aladin_home.py: a new
    # ČHMÚ run about 4 hours after 00/06/12/18 UTC), the Estonian and Latvian gauges (gauges_home.py, hourly by
    # ee_gauges.py's own check). update.yml leaves each to home while it's live here (home_live.py).
    Job("clouds", ["clouds.py"], every=5, timeout=30, priority=1, mac=True),
    # Their scorecard against the airports' METARs (the owner, 01.11.2026: "Yes, build it"), for the ops panel.
    Job("clouds-score", ["clouds_score.py"], every=60, timeout=20, priority=3, mem_mb=300, mac=True),
    Job("aladin-spots", ["aladin_home.py"], every=15, timeout=30, priority=1),
    Job("gauges", ["gauges_home.py"], every=20, timeout=20, priority=2),
]
