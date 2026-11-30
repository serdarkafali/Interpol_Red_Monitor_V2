# ADR 0015: İzleme ve alarmlar: ELK (Elasticsearch, Kibana, Filebeat)

- **Durum:** Kabul edildi
- **Tarih:** 2026-11-29
- **Karar verenler:** Serdar Kafalı
- **İlişkili:** ADR 0006 (kaldırma koruması), ADR 0009–0010 (liste taraması ve bölge
  tutma), ADR 0011 (fotoğraf indirme)

## Bağlam

Sistem artık günlerce kendi başına çalışacak. Bir şey ters gittiğinde (liste taraması
eksik kaldı, kaldırmalar durdu, fotoğraflar inmiyor, kuyruk doluyor) bunu ancak loglara
bakarak fark edebiliyoruz; kimse sürekli loglara bakmaz.

Önceki ADR'lerde "bu durumda alarm verilecek" dediğimiz durumlar birikti:

| Durum | Log olayı / kaynak | Neden önemli |
|---|---|---|
| Ölü mektup kuyruğu doluyor | `ingestor.dlq` topic'ine yazılan olaylar | İşlenemeyen olaylar kayboluyor olabilir |
| Kapsanmayan liste grubu | `list_cover_incomplete` | O grupta kayıtlar görülemiyor; kaldırmalar durur |
| Bölge uzun süredir tutuluyor | `removals_held_back` (bölgeler) | Bir bölge hiç tamamlanmıyorsa orada kaldırma yok |
| Kaldırma engellendi | `removals_blocked` | Koruma eşiği aşıldı, hiçbir kayıt kaldırılmadı |
| Fotoğraf indirme hataları | face-worker hata logları | Yüz karşılaştırması eksik kalır |
| Bilinmeyen ülke kodu | `unknown_country_codes_added` | Ülke tablosu eksik; veri düzeltilmeli |

Ayrıca loglar zaten JSON (`COLLECTOR_LOG_FORMAT=json`) ve kişisel veri içermiyor (yalnızca
`entity_id`); yani toplanıp aranabilir hale getirilmeye hazırlar.

İstek: bu logları bir yerde toplamak, Kibana'dan aramak ve yukarıdaki durumlar için alarm
kurmak.

## Karar

### ELK: Elasticsearch + Kibana + Filebeat, Docker Compose'da `monitoring` profili
- **Filebeat**, Docker'ın container loglarını (`/var/lib/docker/containers`) okur, bizim
  JSON satırlarını `app.*` alanlarına açar (`app.event`, `app.level`, `app.service`) ve
  Elasticsearch'e yollar. Postgres/Kafka gibi düz metin loglar alınmaz (`app.service`
  alanı olmayan satır atılır).
- **Logstash yok.** Loglar zaten JSON olduğu için dönüştürme katmanına gerek yok; bir
  servis (ve JVM, ve bellek) eksik. Logstash, ileride loglara zenginleştirme gerekirse
  eklenir.
- **Elasticsearch** tek düğüm, Java belleği 512 MB, container sınırı 1 GB. Kibana sınırı
  1,5 GB. Yığının toplamı yaklaşık 3 GB RAM ister.
- **Sürüm sabit** (`ELASTIC_VERSION`, şu an 9.4.2): Elastic imajlarında `:latest` yoktur
  ve sürümlerin birbiriyle uyumu önemlidir.
- Hepsi yalnızca `127.0.0.1`'e açılır. Güvenlik açık: `elastic` kullanıcısı (Kibana
  girişi), Kibana'nın iç kullanıcısı `kibana_system` ve Filebeat'in `filebeat_writer`
  kullanıcısı. Filebeat yalnızca `interpol-logs-*` indekslerine yazabilir (en az yetki).
  Şifreler `.env`'de, repoda değil.
- `elastic-init` (bir kez çalışıp çıkan servis) şifreleri, rolü, **30 günlük silme
  politikasını** ve indeks şablonunu kurar. Politika olmazsa loglar diski doldurur.
- İndeksler günlük açılır: `interpol-logs-YYYY.MM.DD`; tek parça, kopyasız (tek düğüm).

### Alarmlar: Kibana içinde
Kibana'nın "kural" (rule) sistemi tüm lisanslarda ücretsizdir; kurallar logları belirli
aralıklarla sorgular ve koşul sağlanınca alarm üretir. Alarmlar Kibana'nın alarm
sayfasında görünür.

**Bildirim kanalı kısıtı:** ücretsiz (Basic) lisansta bir kuralın yapabileceği eylemler
yalnızca *Index* (bir indekse kayıt yaz) ve *Server log*'dur. E-posta, Slack, Webhook,
PagerDuty gibi dış bildirimler ücretli lisans ister (Elastic'in sürüm belgelerine göre;
kurulumda Kibana'nın bağlayıcı listesinden doğrulanacak). Dış bildirim istenmediği için (aşağıda)
bu kısıt bizi etkilemez.

Kuralları `kibana-init` (bir kez çalışıp çıkan servis, `monitoring/kibana-init.sh`)
Kibana'nın API'siyle kurar; tekrar çalıştırılırsa günceller. Her kural "Elasticsearch
query" türündedir: belirli aralıkla son penceredeki log sayısına bakar.

| Kural | Koşul | Kontrol aralığı |
|---|---|---|
| Fotoğraf indirme pes etti | son 15 dk'da `photo_download_given_up` > 0 | 15 dk |
| Ölü mektup kuyruğu | son 5 dk'da `message_dead_lettered` > 0 | 5 dk |
| Bir serviste hata | son 5 dk'da `app.level: error` > 0 | 5 dk |
| Kapsanmayan grup | son 15 dk'da `list_cover_incomplete` > 0 | 15 dk |
| Kaldırma engellendi | son 15 dk'da `removals_blocked` > 0 | 15 dk |
| Bölge uzun süre tutuluyor | son 24 saatte `removals_held_back` > 3 (6 saatlik 4 taramanın hepsi) | 1 saat |
| Bilinmeyen ülke kodu | son 15 dk'da `unknown_country_codes_added` > 0 | 15 dk |
| Bağımlılığa ulaşılamıyor | son 5 dk'da `database_unavailable`, `photo_store_unavailable`, `dependency_unavailable`, `message_retry_scheduled` ya da Kafka bağlantı hatası (`librdkafka`, `FAIL`) > 0 | 5 dk |
| Web girişi kilitlendi | son 5 dk'da `login_locked` > 0 (ADR 0016) | 5 dk |
| Collector sessiz | son 7 saatte collector logu < 1 | 1 saat, **kapalı kurulur** |

Ölü mektup kuyruğu için Kafka'ya ayrıca bakılmaz: ingestor her ölü mektupta
`message_dead_lettered` (seviye `error`) loglar. Collector her zaman çalışmadığı için
"sessiz" kuralı kapalı kurulur; collector sürekli çalışınca Kibana'dan açılır. "Ingestor
sessiz" kuralı yok: ingestor işleyecek olay yokken log yazmaz, sessizliği normaldir.
Hata ve ölü mektup kuralları aynı olayda ikisi birden tetiklenebilir; bu bilerek kabul
edildi (ölü mektup ayrıca adıyla görünsün diye).

## Düşünülen seçenekler

**Prometheus + Grafana.** Sayısal metrikler (istek sayısı, gecikme) için daha uygundur ve
alarm bildirimleri (Telegram, e-posta) ücretsizdir. Ama bizim asıl ihtiyacımız "şu olay
loglandı mı?" ve "logları ara". Bunun için logları da ayrıca toplamak gerekirdi (Loki).
Kullanıcı ELK'yı seçti; ayrıca ELK özgeçmişte yaygın bir beceri. Reddedildi.

**Logstash'li tam ELK.** Daha fazla dönüştürme gücü, ama bu kadar küçük bir yük için ek
bir JVM servisi. Reddedildi (gerekirse sonradan eklenir).

**Filebeat yerine uygulamanın doğrudan Elasticsearch'e yazması.** Elasticsearch
çökerse ya da yavaşlarsa uygulama etkilenirdi; log toplama uygulamadan ayrı kalmalı.
Reddedildi.

**Güvenliği kapatmak.** Yerel bir bilgisayarda kolay görünür, ama loglarda `entity_id`'ler
ve olaylar var ve port yanlışlıkla açılırsa herkes okur. Reddedildi.

**Her şeyi `:latest` ile çekmek.** Elastic imajları bunu desteklemez.

## Karar: dışarıya bildirim yok

Telegram, e-posta gibi dış bildirimler (ElastAlert2, kendi bildirici servisimiz ya da
ücretli lisans) düşünüldü ve **istenmedi**. Alarmlar yalnızca Kibana'da görünür
(Stack Management > Rules). Bedeli: alarmı görmek için Kibana'ya bakmak gerekir.

## Sonuçlar

Loglar tek yerde aranabilir ve 30 gün saklanır; alarm durumları Kibana'da
görülebilir. Kişisel veri loglara girmediği için (yalnızca `entity_id`) Elasticsearch'te
de kişisel veri yoktur.

Kabul edilen bedeller: yaklaşık 3 GB ek RAM (yalnızca `monitoring` profili açıkken);
tek düğüm olduğu için Elasticsearch çökerse log araması durur (loglar Docker'ın
dosyalarında durmaya devam eder, Filebeat kaldığı yerden okur); dış bildirim yok.
