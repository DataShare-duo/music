#!/bin/sh
# The official MySQL entrypoint runs this only when initializing an empty volume.
(
    set -eu
    for password in "$MUSIC_DB_PASSWORD" "$MUSIC_MIGRATE_PASSWORD"; do
        case "$password" in
            ''|*[!0-9a-f]*) exit 1 ;;
        esac
    done
    MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql --protocol=socket -uroot <<SQL
CREATE USER 'music'@'%' IDENTIFIED BY '$MUSIC_DB_PASSWORD';
GRANT SELECT, INSERT, UPDATE, DELETE ON music.* TO 'music'@'%';
CREATE USER 'music_migrate'@'%' IDENTIFIED BY '$MUSIC_MIGRATE_PASSWORD';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, REFERENCES, DROP
    ON music.* TO 'music_migrate'@'%';
SQL
)
