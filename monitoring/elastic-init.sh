#!/bin/sh
# Elasticsearch ilk açıldığında bir kez çalışır ve çıkar (kafka-init gibi). Tekrar
# çalıştırmak güvenlidir: her adım "varsa güncelle" biçimindedir (ADR 0015).
set -eu

for v in ELASTIC_PASSWORD KIBANA_PASSWORD FILEBEAT_PASSWORD; do
  eval "val=\${$v:-}"
  if [ -z "$val" ]; then echo "HATA: .env içinde $v boş. .env.example'a bakın."; exit 1; fi
done

ES="http://elasticsearch:9200"
AUTH="elastic:${ELASTIC_PASSWORD}"

call() {
  # call METHOD YOL JSON_GOVDE — hata olursa (HTTP 4xx/5xx) betik durur.
  curl -sS --fail-with-body -u "$AUTH" -X "$1" "$ES$2" \
    -H 'Content-Type: application/json' -d "$3"
  echo
}

echo "1/4 kibana_system şifresi"
call POST /_security/user/kibana_system/_password \
  "{\"password\":\"${KIBANA_PASSWORD}\"}"

echo "2/4 log yazma rolü ve kullanıcısı (yalnızca interpol-logs-* yazabilir)"
call PUT /_security/role/interpol_log_writer \
  '{"cluster":["monitor"],"indices":[{"names":["interpol-logs-*"],"privileges":["auto_configure","create_index","create_doc","index"]}]}'
call PUT "/_security/user/${FILEBEAT_USERNAME}" \
  "{\"password\":\"${FILEBEAT_PASSWORD}\",\"roles\":[\"interpol_log_writer\"]}"

echo "3/4 saklama politikası: loglar 30 gün sonra silinir"
call PUT /_ilm/policy/interpol-logs \
  '{"policy":{"phases":{"delete":{"min_age":"30d","actions":{"delete":{}}}}}}'

echo "4/4 indeks şablonu"
call PUT /_index_template/interpol-logs \
  '{"index_patterns":["interpol-logs-*"],"priority":500,"template":{"settings":{"number_of_shards":1,"number_of_replicas":0,"index.lifecycle.name":"interpol-logs"},"mappings":{"properties":{"@timestamp":{"type":"date"},"app":{"properties":{"service":{"type":"keyword"},"event":{"type":"keyword"},"level":{"type":"keyword"},"logger":{"type":"keyword"},"entity_id":{"type":"keyword"}}}}}}}'

echo "elastic-init tamam"
