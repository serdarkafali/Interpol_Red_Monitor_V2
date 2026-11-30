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

(yapılacak)

## 3. SeaweedFS durdu

(yapılacak)
