from data_loader import load_clean_data, get_aligned_prices, get_eligible_tickers

# Premier lancement : lit l'Excel et crée data_cache.pkl ; ensuite : 0,10 s
data = load_clean_data("Data_projets_M1EEF - fige.xlsx")

# Changer librement devise (EUR, USD, GBP, JPY, CNY, CAD) et calendrier ('union' ou 'intersection')
px_eur = get_aligned_prices(data, currency="EUR", calendar_mode="union")

# Filtrage dynamique d'éligibilité (ici : 1 042 en 2018, 1 059 en 2019, 1 075 en 2020)
elig_2018 = get_eligible_tickers(px_eur, "2017-12-28", "2018-12-28", min_coverage=0.90)

# Accès direct aux tables propres et à l'audit complet
q20 = data["qualitativ"][2020]
ext_spx = data["audit"]["prices_spx"]["extreme_moves_after_ffill"]
