"""Initialize a new deployment's local secrets, keeping existing values on redeploy."""

from pathlib import Path
from secrets import token_hex

env_path = Path(__file__).with_name(".env")
if not env_path.exists():
    fields = {
        "MYSQL_ROOT_PASSWORD": token_hex(32),
        "MUSIC_DB_PASSWORD": token_hex(32),
        "MUSIC_MIGRATE_PASSWORD": token_hex(32),
        "MUSIC_IMAGE_TAG": "local",
        "MUSIC_DOMAIN": "music-share.bot.cd",
        "MUSIC_CADDY_CONFIG": "Caddyfile.bootstrap",
        "MUSIC_ANDROID_CERT_SHA256": "",
        "MUSIC_MAIL_CODE_SECRET": token_hex(32),
        "MUSIC_CA_KID": "",
        "MUSIC_CA_HMAC": "",
        "MUSIC_CA_EMAIL": "",
    }
    env_path.touch(mode=0o600, exist_ok=False)
    env_path.write_text(
        "".join(f"{key}={value}\n" for key, value in fields.items()), encoding="utf-8"
    )
