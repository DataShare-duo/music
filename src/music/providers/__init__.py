from typing import Literal, get_args

AppSource = Literal["kuwo", "netease", "kugou", "audius", "fma"]
TrackSource = AppSource | Literal["soda", "qq"]

APP_SOURCES = get_args(AppSource)
LEGACY_SOURCES = ("soda", "qq", "kugou", "netease", "kuwo")
HTTPS_ONLY_SOURCES = frozenset({"audius", "fma"})
