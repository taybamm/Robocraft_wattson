# BDG2 data: attribution and licence

The files `data/electricity.csv`, `data/electricity_cleaned.csv`, `data/weather.csv`, `data/BDG_metadata.csv` and the tables derived from them in `data/wattson.db` come from:

**The Building Data Genome Project 2 (BDG2)**
Miller, C., Kathirgamanathan, A., Picchetti, B., et al. "The Building Data Genome Project 2, energy meter data from the ASHRAE Great Energy Predictor III competition." *Scientific Data* 7, 368 (2020). https://doi.org/10.1038/s41597-020-00712-x
Repository: https://github.com/buds-lab/building-data-genome-project-2

**Licence:** Creative Commons Attribution-ShareAlike 4.0 (CC BY-SA 4.0), as stated in the repository's `LICENSE` file. Full text: https://creativecommons.org/licenses/by-sa/4.0/legalcode

## What we changed

The source files are unchanged. Our derived data is:
- `electricity_cleaned.csv`, the cleaned meter file published with BDG2;
- `wattson.db`, which holds the same data in SQLite;
- the forecasting model in `models/`, which we trained on the education-building meters. These are 604 meters, 405 of which have under 5% zero or missing values.

Under the ShareAlike term, any redistributed derived data stays under CC BY-SA 4.0 with this attribution.

## Limits

The data covers whole buildings at 19 sites in North America and Europe, 2016–2017. It validates the forecasting method, not the Jordanian labs.
