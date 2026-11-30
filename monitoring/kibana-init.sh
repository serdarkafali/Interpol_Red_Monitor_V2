#!/bin/sh
# Kibana hazır olunca alarm kurallarını bir kez kurar ve çıkar (ADR 0015).
# Tekrar çalıştırmak güvenlidir: kural varsa günceller. Kurallar dışarıya bildirim
# göndermez; alarmlar Kibana'da (Stack Management > Rules) görünür.
set -eu

if [ -z "${ELASTIC_PASSWORD:-}" ]; then
  echo "HATA: .env içinde ELASTIC_PASSWORD boş."; exit 1
fi

KIBANA="http://kibana:5601"
AUTH="elastic:${ELASTIC_PASSWORD}"

# rule ID AD ARALIK_DK SORGU KARSILASTIRMA ESIK PENCERE PENCERE_BIRIMI ACIK
#   SORGU: Elasticsearch sorgusu (JSON); KARSILASTIRMA: ">" ya da "<"
#   Kural her ARALIK_DK dakikada bir son PENCERE içindeki log sayısına bakar.
rule() {
  id=$1 name=$2 interval=$3 query=$4 cmp=$5 threshold=$6 window=$7 unit=$8 enabled=$9
  esq=$(printf '%s' "$query" | sed 's/"/\\"/g')
  common=$(cat <<JSON
"name":"$name","tags":["interpol"],"schedule":{"interval":"${interval}m"},"actions":[],
"params":{"searchType":"esQuery","index":["interpol-logs-*"],"timeField":"@timestamp",
"esQuery":"$esq","size":0,"thresholdComparator":"$cmp","threshold":[$threshold],
"timeWindowSize":$window,"timeWindowUnit":"$unit"}
JSON
)
  code=$(curl -sS -o /tmp/out -w '%{http_code}' -u "$AUTH" -X POST \
    "$KIBANA/api/alerting/rule/$id" -H 'kbn-xsrf: true' -H 'Content-Type: application/json' \
    -d "{\"rule_type_id\":\".es-query\",\"consumer\":\"stackAlerts\",\"enabled\":$enabled,$common}")
  if [ "$code" = "409" ]; then
    # Kural zaten var: ayarlarını güncelle (açık/kapalı durumuna dokunulmaz).
    code=$(curl -sS -o /tmp/out -w '%{http_code}' -u "$AUTH" -X PUT \
      "$KIBANA/api/alerting/rule/$id" -H 'kbn-xsrf: true' -H 'Content-Type: application/json' \
      -d "{$common}")
  fi
  case "$code" in
    2*) echo "tamam: $name" ;;
    *)  echo "HATA ($code): $name"; cat /tmp/out; echo; exit 1 ;;
  esac
}

event() { printf '{"query":{"term":{"app.event":"%s"}}}' "$1"; }

rule interpol-photo-download-given-up "Fotoğraf indirme pes etti" 15 \
  "$(event photo_download_given_up)" ">" 0 15 m true
rule interpol-message-dead-lettered "Ölü mektup kuyruğuna olay yazıldı" 5 \
  "$(event message_dead_lettered)" ">" 0 5 m true
rule interpol-error-level "Bir serviste hata (level: error)" 5 \
  '{"query":{"term":{"app.level":"error"}}}' ">" 0 5 m true
rule interpol-list-cover-incomplete "Liste taramasında kapsanmayan grup" 15 \
  "$(event list_cover_incomplete)" ">" 0 15 m true
rule interpol-removals-blocked "Kaldırmalar engellendi" 15 \
  "$(event removals_blocked)" ">" 0 15 m true
# Tarama 6 saatte bir: 24 saatte 4 taramanın hepsinde bölge tutulduysa alarm.
rule interpol-removals-held-back-long "Bölge 24 saattir tutuluyor" 60 \
  "$(event removals_held_back)" ">" 3 24 h true
rule interpol-unknown-country-codes "Bilinmeyen ülke kodu eklendi" 15 \
  "$(event unknown_country_codes_added)" ">" 0 15 m true
# Bir servis veritabanına, fotoğraf deposuna ya da Kafka'ya ulaşamıyor (Faz 8 denemeleri,
# docs/failure-drills.md). Servisler çökmez, bekler; bu alarm bekledikleri sürece verir.
rule interpol-dependency-unavailable "Bir servis veritabanına, depoya ya da Kafka'ya ulaşamıyor" 5 \
  '{"query":{"bool":{"minimum_should_match":1,"should":[{"terms":{"app.event":["database_unavailable","photo_store_unavailable","dependency_unavailable","message_retry_scheduled"]}},{"bool":{"filter":[{"term":{"app.logger":"librdkafka"}},{"prefix":{"app.event":"FAIL"}}]}}]}}}' \
  ">" 0 5 m true
# Web girişinde art arda yanlış şifre: giriş kilitlendi (ADR 0016).
rule interpol-login-locked "Web girişi yanlış denemeler yüzünden kilitlendi" 5 \
  "$(event login_locked)" ">" 0 5 m true
# Collector 6 saatte bir tarar; 7 saattir hiç log yoksa durmuş olabilir. Collector
# her zaman çalışmadığı için kapalı kurulur; collector'ı sürekli açınca Kibana'dan açın.
rule interpol-collector-silent "Collector 7 saattir sessiz" 60 \
  '{"query":{"term":{"app.service":"collector"}}}' "<" 1 7 h false

echo "kibana-init tamam"
