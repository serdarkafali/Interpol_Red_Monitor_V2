# Hata denemeleri (Faz 8)

Servisleri bilerek durdurup sistemin nasıl davrandığına baktık. Denemelerde yalnızca
uydurma veri kullanıldı (`scripts/produce_fake_events.py`, `1900/...` kayıtları).

Her deneme: **ne yapıldı → beklenen → görülen → düzeltme**.

## 1. Postgres durdu

Komutlar:

```powershell
docker compose stop postgres
uv run --env-file .env python scripts/produce_fake_events.py
docker compose logs ingestor --since 1m
docker compose start postgres
```

| Servis | Beklenen | Görülen | Düzeltme |
|---|---|---|---|
| web | Çalışmaya devam eder, "veritabanına ulaşılamıyor" der | Ayakta kaldı, ama her sayfa **Internal Server Error** (500) verdi ve her istek uzun bir hata yığını (`level: error`) logladı | Veritabanı hatası artık kısa bir sayfa gösterir (`503`, "Veritabanına şu an ulaşılamıyor"), log tek satırlık uyarı: `database_unavailable`. Fotoğraf deposu için aynısı: `photo_store_unavailable` |
| ingestor | Çökmez, `message_retry_scheduled` ile bekler; Postgres gelince devam eder, mesaj kaybolmaz | Beklendiği gibi: `message_retry_scheduled` (`TransientError`), bekleme her denemede ikiye katlanıp 60 sn'de sabitlendi. Postgres gelince olaylar işlendi; `1900/4` ve `1900/5` tasarım gereği ölü mektup kuyruğuna gitti, `1900/2`'nin geçersiz kilosu atıldı. Kayıp yok | Gerek yok. Not: Postgres döndükten sonra işlemeye başlaması en fazla 60 sn sürebilir |

Kibana: yeni kural "Bir servis veritabanına ya da depoya ulaşamıyor" bu uyarılarla
alarm verir.

## 2. Kafka durdu

Komutlar:

```powershell
docker compose stop kafka
docker compose logs ingestor --since 1m
docker compose start kafka
uv run --env-file .env python scripts/produce_fake_events.py
docker compose exec kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server kafka:19092 --describe --group ingestor
```

| Servis | Beklenen | Görülen | Düzeltme |
|---|---|---|---|
| ingestor | Çökmez, Kafka gelince kendiliğinden bağlanır | Ayakta kaldı (`Up`, yeniden başlamadı). Ama Kafka istemci kütüphanesi (librdkafka) her bağlanma denemesinde, istemci başına ~3 sn'de bir `level: error` bir `FAIL` satırı yazdı: saatte binlerce satır, her biri "hata" alarmını tetikler | `KafkaConnectionFailureFilter` (`libs/observability`): bu satırlar uyarıya (`warning`) indirilir, her istemci için dakikada bir satır geçer, sonraki satır kaç tanesinin atlandığını söyler. Kafka kesintisi "bağımlılığa ulaşılamıyor" alarmına eklendi |
| web | Etkilenmez (Kafka kullanmıyor) | Sayfalar normal açıldı | Gerek yok |
| yeniden bağlanma | Kafka gelince bekleyen olaylar işlenir, LAG 0 | ingestor kendiliğinden yeniden bağlandı; sahte olaylardan sonra üç bölümün (partition) hepsinde LAG 0 (okunmayı bekleyen mesaj yok). Filtreden sonra Kafka kapanınca istemci başına tek bir `warning` satırı düştü | Gerek yok |

## 3. SeaweedFS durdu

Komutlar:

```powershell
docker compose stop seaweedfs
docker compose logs web face-worker --since 2m
docker compose start seaweedfs
```

| Servis | Beklenen | Görülen | Düzeltme |
|---|---|---|---|
| web | Liste ve detay sayfaları açılır, yalnızca fotoğraflar gelmez; fotoğraf adresi "Fotoğraf deposuna şu an ulaşılamıyor" der | Beklendiği gibi; `photo_store_unavailable` uyarısı loglandı, servis ayakta kaldı | Gerek yok (1. denemede eklenen sayfa burada da işe yaradı) |
| face-worker | Çökmez; iş varsa `dependency_unavailable` ile bekler | Ayakta kaldı | Gerek yok |
| geri gelme | SeaweedFS gelince fotoğraflar yeniden görünür | Fotoğraflar geri geldi | Gerek yok |

## CI'da çıkan yan bulgu: Alembic logger'ları kapatıyordu

2. denemenin düzeltmesinden sonra CI'da `test_librdkafka_logs_are_rendered_as_json`
düştü: testte **hiç** log satırı yoktu. Sebep: Alembic, migration başlarken
`fileConfig(...)` çağırır ve bu varsayılan olarak o ana kadar oluşmuş bütün logger'ları
kapatır. Yeni filtre testi `librdkafka` logger'ını erkenden oluşturduğu için, Docker'lı
testlerdeki migration'lar onu kapattı. Yerelde Docker'lı testler çalışmadığı için
görünmedi.

Düzeltme: `libs/db/src/interpol_db/migrations/env.py` içinde
`fileConfig(..., disable_existing_loggers=False)`. Canlı sistemi etkilemiyordu
(migration'lar ayrı `migrate` container'ında çalışır); yalnızca aynı süreçte çalışan
testleri.

## Özet

| Deneme | Bulunan sorun | Düzeltme |
|---|---|---|
| Postgres durdu | Web her sayfada 500 ve uzun hata yığını | Kısa "ulaşılamıyor" sayfası (503), tek satır uyarı |
| Kafka durdu | Kafka kütüphanesi saatte binlerce `error` satırı | Uyarıya indirme, istemci başına dakikada bir satır |
| SeaweedFS durdu | — | — |
| (CI) | Alembic var olan logger'ları kapatıyordu | `disable_existing_loggers=False` |

Her kesinti için Kibana'da "Bir servis veritabanına, depoya ya da Kafka'ya ulaşamıyor"
alarmı var; servislerin hiçbiri çökmedi ve kesinti bitince hepsi kendiliğinden devam etti.
