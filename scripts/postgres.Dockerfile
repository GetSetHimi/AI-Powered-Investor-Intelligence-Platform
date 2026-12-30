FROM postgres:17-alpine
COPY init-role.sh /docker-entrypoint-initdb.d/init-role.sh
