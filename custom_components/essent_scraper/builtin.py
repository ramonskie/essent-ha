"""Built-in mapping, used when no mapping file is configured.

These are the same formulas as homeassistant/essent_mapping.example.yaml in
the app repository, so the integration writes the helpers the dashboard
already uses. Override them by pointing the integration at a mapping file.
"""

from __future__ import annotations

BUILTIN_DERIVED: dict[str, dict[str, object]] = {
    "all_in_piek": {
        "entity": "input_number.ha_energy_all_in_dubbeltarief_piek_stroom",
        "formula": "round(stroom_normaal_excl * 1.21, 5)",
    },
    "all_in_dal": {
        "entity": "input_number.ha_energy_all_in_dubbeltarief_dal_stroom",
        "formula": "round(stroom_dal_excl * 1.21, 5)",
    },
    "all_in_gas": {
        "entity": "input_number.ha_energy_all_in_enkeltarief_gas",
        "formula": "round(gas_excl * 1.21, 5)",
    },
    "teruglevering_all_in": {
        "entity": "input_number.ha_energy_teruglevering_all_in_enkeltarief_stroom",
        "formula": "round(abs(teruglevering_excl), 5)",
    },
    "vaste_leveringskosten_stroom": {
        "entity": "input_number.energy_vaste_leveringskosten_stroom",
        "formula": "round(vast_stroom_jaar_excl * 1.21, 2)",
    },
    "vaste_leveringskosten_gas": {
        "entity": "input_number.energy_vaste_leveringskosten_gas",
        "formula": "round(vast_gas_jaar_excl * 1.21, 2)",
    },
    "netbeheerkosten_stroom": {
        "entity": "input_number.energy_netbeheerkosten_stroom",
        "formula": "round(netbeheer_stroom_jaar_excl * 1.21, 2)",
    },
    "netbeheerkosten_gas": {
        "entity": "input_number.energy_netbeheerkosten_gas",
        "formula": "round(netbeheer_gas_jaar_excl * 1.21, 2)",
    },
    "all_in_enkelvoudig_stroom": {
        "entity": "input_number.energy_all_in_enkeltarief_stroom",
        "formula": "round((stroom_normaal_excl + stroom_dal_excl) / 2 * 1.21, 5)",
    },
    "all_in_enkelvoudig_gas": {
        "entity": "input_number.energy_all_in_enkeltarief_gas",
        "formula": "round(gas_excl * 1.21, 5)",
    },
    "vermindering_energiebelasting": {
        "entity": "input_number.energy_vermindering_energiebelasting_stroom",
        "formula": "round(vermindering_eb_jaar_excl * 1.21, 2)",
        "optional": True,
    },
}
