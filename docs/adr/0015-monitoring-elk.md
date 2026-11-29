# ADR 0015: İzleme ve alarmlar: ELK (Elasticsearch, Kibana, Filebeat)

- **Durum:** Kabul edildi (1. adım: log toplama; alarm kuralları sonraki adımlarda)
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

### Alarmlar: önce Kibana içinde
Kibana'nın "kural" (rule) sistemi tüm lisanslarda ücretsizdir; kurallar logları belirli
aralıklarla sorgular ve koşul sağlanınca alarm üretir. Alarmlar Kibana'nın alarm
sayfasında görünür.

**Bildirim kanalı kısıtı:** ücretsiz (Basic) lisansta bir kuralın yapabileceği eylemler
yalnızca *Index* (bir indekse kayıt yaz) ve *Server log*'dur. E-posta, Slack, Webhook,
PagerDuty gibi dış bildirimler ücretli lisans ister (Elastic'in sürüm belgelerine göre;
kurulumda Kibana'nın bağlayıcı listesinden doğrulanacak). Bu yüzden ilk sürümde alarmlar
Kibana'da görünür; Telegram/e-posta gibi dışarıya bildirim ayrı bir karardır (aşağıda).

Alarm eşikleri (kurulum adımında belirlenir ve bu tabloda güncellenir):

| Kural | Koşul (taslak) | Kontrol aralığı |
|---|---|---|
| Kapsanmayan grup | son 12 saatte `list_cover_incomplete` ≥ 1 | 15 dk |
| Bölge uzun süre tutuluyor | `removals_held_back` 24 saattir her taramada var | 1 saat |
| Kaldırma engellendi | `removals_blocked` ≥ 1 | 15 dk |
| Hata seviyesi | `app.level: error` ≥ 1 (herhangi servis) | 5 dk |
| Servis sessiz | `ingestor` 1 saattir hiç log yazmadı | 15 dk |
| Ölü mektup kuyruğu | `ingestor.dlq` yeni olay | ayrı adım (log değil, Kafka) |

Ölü mektup kuyruğu logda değil Kafka'da durur; ingestor yazarken bir log satırı
(`dead_letter_written`) ürettiği doğrulanırsa o logdan alarm kurulur, değilse bir log
satırı eklenir.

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

## Açık karar: dışarıya bildirim

Kibana'da görünen alarm, Kibana'yı açmayan birine ulaşmaz. Seçenekler:

1. **Yalnızca Kibana** (şimdiki durum): bedava, sıfır ek kod; alarm için Kibana'ya
   bakmak gerekir.
2. **ElastAlert2** (ayrı açık kaynak servis): kuralları dosyadan okur, Telegram/e-posta
   ücretsiz gönderir; bir servis ve ek bir kural dili.
3. **Kendi küçük bildirici servisimiz** (Elasticsearch'i sorgulayıp Telegram'a yazar):
   tam kontrol, ama bakımı bize ait.
4. **Ücretli lisans**: bu proje için mantıksız.

Karar: 1. adımdan sonra verilecek.

## Sonuçlar

Loglar tek yerde aranabilir ve 30 gün saklanır; alarm durumları Kibana'da
görülebilir. Kişisel veri loglara girmediği için (yalnızca `entity_id`) Elasticsearch'te
de kişisel veri yoktur.

Kabul edilen bedeller: yaklaşık 3 GB ek RAM (yalnızca `monitoring` profili açıkken);
tek düğüm olduğu için Elasticsearch çökerse log araması durur (loglar Docker'ın
dosyalarında durmaya devam eder, Filebeat kaldığı yerden okur); ücretsiz lisansta dış
bildirim yok.
