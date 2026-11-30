# Mimari

Sistem, Interpol'ün herkese açık Red Notice listesini düzenli tarar, kayıtları
PostgreSQL'de güncel tutar, fotoğraflardaki yüzleri vektöre çevirip benzerlerini bulur
ve sonuçları giriş korumalı bir web arayüzünde gösterir. Kararların gerekçeleri
[`adr/`](adr) altında; bu belge parçaların nasıl birleştiğini anlatır.

## Bileşenler

```mermaid
flowchart LR
    API[(Interpol API)]
    C[collector]
    K{{Kafka<br/>interpol.notices.v1}}
    DLQ{{ingestor.dlq}}
    I[ingestor]
    PG[(PostgreSQL<br/>+ pgvector)]
    FW[face-worker]
    S3[(SeaweedFS<br/>S3 API)]
    W[web]
    U((Kullanıcı))

    API -- liste + detay --> C
    C -- observed / seen / removed --> K
    K --> I
    I -- işlenemeyen --> DLQ
    I -- upsert --> PG
    PG -- indirilecek foto --> FW
    API -- fotoğraf --> FW
    FW -- dosya --> S3
    FW -- yüz vektörü, eşleşme --> PG
    PG -- salt okunur --> W
    S3 -- fotoğraf --> W
    W -- giriş --> U
```

| Bileşen | Görevi | Neyi yazar | ADR |
|---|---|---|---|
| collector | Listeyi 6 saatte bir tarar, aradaki zamanda detayları sırayla yeniler; olay üretir | Kafka (`interpol.notices.v1`), yerel durum dosyaları | 0005, 0006, 0007, 0009, 0010 |
| Kafka | Olayları sıralı ve kalıcı tutar (7 gün); collector ile ingestor'u birbirinden ayırır | — | 0002, 0005 |
| ingestor | Olayları veritabanına yazar; işlenemeyeni `ingestor.dlq`'ya koyar | PostgreSQL (`notices` ve alt tablolar) | 0008 |
| PostgreSQL + pgvector | Tek doğruluk kaynağı: kayıtlar, fotoğraf bilgileri, yüz vektörleri (HNSW indeksi), eşleşmeler | — | 0004, 0012 |
| face-worker | İndirilmemiş fotoğrafları indirir, yüzleri bulur (YuNet), vektöre çevirir (SFace), benzerleri arar | SeaweedFS, `notice_photos`, `faces`, `face_matches` | 0011, 0012 |
| SeaweedFS | Fotoğraf dosyaları (S3 uyumlu nesne deposu) | — | 0011 |
| web | Arama, detay, olası eşleşmeler; giriş sayfası; sadece okur | — (veritabanına salt okunur kullanıcı) | 0013, 0014, 0016 |
| migrate | Bir kez çalışır: şemayı günceller (Alembic), web'in salt okunur kullanıcısını kurar | Şema | 0004, 0013 |
| ELK (Filebeat, Elasticsearch, Kibana) | Logları toplar, 30 gün saklar, alarm kurallarını çalıştırır | — | 0015 |

## Bir kaydın yolculuğu

1. **Tarama.** collector listeyi sorgular. Bir sorgu en fazla 160 sonuç döndürdüğü için
   büyük gruplar cinsiyet, uyruk, yaş, yakalama kararını veren ülke ve gerekirse soyadı
   parçalarına bölünür, ta ki her grup 160'ın altına inene kadar (ADR 0006, 0007, 0009).
2. **Olay.** Listede görülen her kayıt için `notice.seen`; detayı çekilen kayıt için tam
   veriyi taşıyan `notice.observed` (içerik özeti `content_hash` ile); art arda iki tam
   taramada görülmeyen kayıt için `notice.removed` (ADR 0005, 0006). Bir bölge eksik
   okunduysa sadece o bölgenin kaldırmaları bekletilir (ADR 0010). Olayın anahtarı
   `entity_id`: aynı kaydın olayları aynı bölüme (partition) düşer ve sırası korunur.
3. **Yazma.** ingestor olayı tek bir transaction'da yazar, ancak commit'ten **sonra**
   Kafka'daki yerini (offset) kaydeder. Çökme olursa olay tekrar gelir; yazmalar
   idempotent olduğu için sonuç değişmez (en az bir kez teslim). İçerik özeti aynıysa hiç
   yazmaz. Zaman karşılaştırmaları sırasız gelen olayların da doğru sonuç vermesini sağlar
   (ADR 0008). İçerik değişince bir veritabanı tetikleyicisi `updated_at`'i ilerletir;
   web bunu kırmızı kart olarak gösterir (ADR 0014).
4. **Fotoğraf.** face-worker işini Kafka'dan değil veritabanından seçer (`downloaded_at`
   boş satırlar): yarış durumu yok, başarısız indirme kendiliğinden tekrar denenir
   (1, 2, 4, 8 saat; 5 denemeden sonra vazgeçer). İstekler arasında 5–8 sn beklenir
   (ADR 0011).
5. **Yüz.** İndirilen fotoğrafta YuNet yüzleri bulur, SFace 128 boyutlu bir vektör üretir.
   pgvector'ün HNSW indeksi en yakın 10 yüzü kosinüs uzaklığıyla getirir; benzerliği
   0,443'ün üstündekiler `face_matches`'e "olası eşleşme" olarak yazılır (ADR 0012).
6. **Gösterim.** web veritabanına salt okunur bir kullanıcıyla bağlanır. Bir aramanın beş
   sorgusu (kartlar, toplam, üç filtre sayısı) tek bir `REPEATABLE READ` bağlantıda çalışır,
   hepsi aynı anı görür. Fotoğraflar web üzerinden SeaweedFS'ten okunur; tarayıcı depoya
   hiç bağlanmaz (ADR 0013).

## Tasarım ilkeleri

| İlke | Nerede |
|---|---|
| Servisler birbirini doğrudan çağırmaz | collector → Kafka → ingestor; face-worker işini veritabanından seçer |
| Her yazma idempotent | `ON CONFLICT DO UPDATE`, içerik özeti, sabit kimlikli init betikleri |
| Kaynak veri dönüştürülmeden taşınır | Olay Interpol'ün cevabını aynen taşır; temizlik consumer'da (ADR 0005) |
| Eksik bilgiyle silme yapılmaz | İki tam tarama kuralı, bölge bekletme, kaldırma eşiği (ADR 0006, 0010) |
| En az yetki | web salt okunur; Filebeat sadece kendi indeksine yazar; servisler root değil; CI sadece `packages: write` |
| Her ağ çağrısında zaman aşımı | Veritabanı 5 sn, depo 5/15 sn, Interpol istekleri |
| Kişisel veri loglara girmez | Loglarda sadece `entity_id`; denenen kullanıcı adı bile loglanmaz |
| Kesinti çökme değildir | Servisler bekler, uyarı loglar, kesinti bitince devam eder (`failure-drills.md`) |

## İzleme ve işletim

- Bütün servisler JSON log yazar (structlog, ADR 0003). Filebeat Docker'ın log dosyalarını
  okur, Elasticsearch'e gönderir; Kibana'da aranır ve 10 alarm kuralı çalışır (ADR 0015).
- Her servisin bellek sınırı var; face-worker'ın CPU sınırı da (ADR 0017).
- İşletim, yedekleme ve alarm karşılıkları: [`runbook.md`](runbook.md).

## Dağıtım

```mermaid
flowchart LR
    PR[Pull request] --> CI[CI: ruff, mypy, deptry,<br/>import-linter, pytest, pip-audit]
    PR --> IMG[Images: 5 imaj build + Trivy]
    M[main'e merge] --> PUSH1[GHCR: main, sha-xxxx]
    T[v1.2.3 etiketi] --> PUSH2[GHCR: 1.2.3, 1.2, latest]
```

İmajlar `ghcr.io/serdarkafali/interpol-monitor-<servis>`. Yayımlanan bir sürümü
çalıştırmak: `docker-compose.release.yml` ile `pull` + `up --no-build` (ADR 0019).

## Bilinen sınırlar

| Sınır | Neden / ne zaman ele alınır |
|---|---|
| Tek makine: Kafka tek broker, Elasticsearch tek düğüm, tek face-worker | Bu veri boyutu için yeterli; ölçüm gerekirse `SKIP LOCKED` ile birden çok face-worker (ADR 0011) |
| `LIMIT 10` ve 0,443 eşiği sahte/test verisiyle seçildi | Gerçek veriyle yeniden ölçülecek (Faz 8'in açık maddesi) |
| SFace, ticari modellere göre daha çok gerçek eşleşme kaçırır | Lisans özgürlüğü için bilerek kabul edildi (ADR 0012) |
| Silinen kayıtların 50 gün sonra temizlenmesi henüz otomatik değil | ADR 0004'te ileri bir iş olarak bırakıldı |
| Oturumlar web'in belleğinde; tek kullanıcı | Çok kullanıcıda ortak oturum deposu ve roller (ADR 0016) |
| Alarmlar sadece Kibana'da | Dış bildirim istenmedi (ADR 0015) |
| HTTPS yok | Her şey `127.0.0.1`'de; dışarı açılırsa önüne HTTPS'li bir proxy ve `WEB_COOKIE_SECURE=true` |
