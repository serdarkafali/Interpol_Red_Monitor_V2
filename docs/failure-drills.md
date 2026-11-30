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

(yapılacak)
