# İşletim kılavuzu (runbook)

Sistemi çalıştırmak, izlemek, yedeklemek ve bir alarm gelince ne yapılacağı. Bütün
komutlar repo klasöründe, PowerShell'de çalıştırılır. Şifreler `.env`'dedir
(`.env.example`'dan kopyalanır); bu dosya repoya girmez.

## 1. Başlatma ve durdurma

| Ne | Komut |
|---|---|
| Temel sistem (postgres, kafka, seaweedfs, migrate, ingestor, web) | `docker compose up -d` |
| + izleme (Elasticsearch, Kibana, Filebeat, alarmlar) | `docker compose --profile monitoring up -d` |
| + collector (Interpol taraması; `COLLECTOR_DRY_RUN` kararı sende) | `docker compose --profile collector up -d collector` |
| + face-worker (fotoğraf indirme, yüz bulma) | `docker compose --profile face-worker up -d face-worker` |
| Yerel build yerine yayımlanmış imajlarla (ADR 0019) | `docker compose -f docker-compose.yml -f docker-compose.release.yml pull` sonra `... up -d --no-build`; sürüm `$env:IMAGE_TAG="1.0.0"` |
| Durdurma (veriler kalır) | `docker compose --profile monitoring --profile collector --profile face-worker stop` |
| Kaldırma (container'lar silinir, volume'lar kalır) | `docker compose --profile monitoring --profile collector --profile face-worker down` |

**Asla** `down -v` çalıştırma: `-v` volume'ları, yani veritabanını, Kafka'yı, fotoğrafları
ve logları siler.

postgres ve kafka `restart: unless-stopped` ile çalışır: Docker Desktop açılınca
kendiliğinden başlarlar (elle `stop` edilmedilerse).

## 2. Sağlık kontrolü

```powershell
docker compose ps                 # hepsi Up; healthcheck'li olanlar (healthy)
docker stats --no-stream          # bellek, sınırına yakın olan var mı (ADR 0017)
docker compose logs <servis> --since 10m
```

| Adres | Ne |
|---|---|
| `http://127.0.0.1:8000` | Web arayüzü (giriş: `WEB_USERNAME` + şifren) |
| `http://127.0.0.1:8000/healthz` | Web ayakta mı ("ok") |
| `http://127.0.0.1:5601` | Kibana (kullanıcı `elastic`, şifre `ELASTIC_PASSWORD`) |

"Restarting" gören bir servis ya çöküyor ya da bellek sınırına çarpıyordur:
`docker compose logs <servis> --tail 50` ve `docker stats --no-stream`.

## 3. Yedekleme ve geri yükleme

Yedeklenen: PostgreSQL (kayıtlar, fotoğraf bilgileri, yüz vektörleri, eşleşmeler).
Yedeklenmeyen ve neden:

| Ne | Neden yedeklenmiyor |
|---|---|
| SeaweedFS (fotoğraf dosyaları) | Interpol'den yeniden indirilebilir; face-worker eksikleri tamamlar |
| Kafka | Geçici bir kuyruk; veri veritabanına yazıldıktan sonra Kafka'daki kopyası gereksiz, 7 günde silinir |
| Elasticsearch | Loglar zaten 30 günde silinir |

**Yedek al:**

```powershell
.\scripts\backup-db.ps1
```

`backups\interpol-YYYYMMDD-HHMMSS.dump` oluşur. Yedek **kişisel veri** içerir: bu
bilgisayardan çıkmamalı, repoya girmez (`.gitignore`). Ne zaman: gerçek veriye geçmeden
önce, büyük bir değişiklikten (migration, sürüm yükseltme) önce ve düzenli olarak.

**Geri yükle:**

```powershell
.\scripts\restore-db.ps1 -File backups\interpol-20261130-230000.dump
```

Betik `YES` yazmanı ister, sonra veritabanını kullanan servisleri durdurur, yedeği geri
yükler (`pg_restore --clean --if-exists --single-transaction`: ya hepsi ya hiçbiri) ve
web ile ingestor'u yeniden başlatır.

**Bir yedeğin işe yaradığını bilmenin tek yolu geri yüklemeyi denemektir.** Ayda bir:
yedek al, geri yükle, web'de kayıt sayısının aynı olduğuna bak.

PowerShell betik çalıştırmayı reddederse ("running scripts is disabled"), sadece o pencere
için: `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`.

## 4. Şifre değiştirme

| Şifre | Nasıl |
|---|---|
| Web girişi | `uv run interpol-web-hash-password` → çıkan satırı `.env`'e → `docker compose up -d web` |
| Web'in veritabanı kullanıcısı (`WEB_DATABASE_PASSWORD`) | `.env`'de değiştir → `docker compose up -d migrate web` (migrate `reader_user` adımında şifreyi günceller) |
| Elasticsearch / Kibana / Filebeat | `.env`'de değiştir → `docker compose --profile monitoring up -d --force-recreate elastic-init kibana filebeat` |
| PostgreSQL ana kullanıcı (`POSTGRES_PASSWORD`) | Sadece ilk kurulumda okunur. Sonradan: `docker compose exec postgres psql -U interpol -d interpol -c "ALTER USER interpol PASSWORD '...'"`, sonra `.env` ve `docker compose up -d` |

`KIBANA_ENCRYPTION_KEY` değiştirilmez: değişirse kayıtlı alarm kuralları okunamaz.

## 5. Alarm gelince

Alarmlar Kibana'da: **Stack Management → Rules** (ADR 0015). Logları görmek için
**Discover**, data view `interpol-logs-*`, alarmın olayıyla arama (`app.event: "..."`).

| Alarm | Ne demek | İlk bakılacak |
|---|---|---|
| Bir serviste hata | Bir serviste `level: error` log | Discover: `app.level: "error"` → hangi servis, hangi olay; `exception` alanı |
| Bağımlılığa ulaşılamıyor | Postgres, SeaweedFS ya da Kafka'ya ulaşılamıyor; servisler bekliyor | `docker compose ps`: kapalı olan servis; `docker compose up -d <o servis>`. Servisler kendiliğinden devam eder (`docs/failure-drills.md`) |
| Ölü mektup kuyruğu | ingestor bir olayı işleyemedi, `ingestor.dlq`'ya koydu | Discover: `app.event: "message_dead_lettered"` → `error_type`, `error_detail`, `entity_id` |
| Fotoğraf indirme pes etti | 5 denemede inmedi | Discover: `photo_download_given_up` → `reason`; çoksa Interpol'e erişim ya da hız sınırı |
| Kapsanmayan grup | Liste taramasında bir grup tam görülemedi; o grupta kaldırmalar durur | Discover: `list_cover_incomplete` (ADR 0009) |
| Bölge 24 saattir tutuluyor | Bir bölge 4 taramadır tamamlanmadı | Discover: `removals_held_back` → `regions` (ADR 0010) |
| Kaldırmalar engellendi | Koruma eşiği aşıldı, hiçbir kayıt kaldırılmadı | Discover: `removals_blocked` (ADR 0006). Interpol'de büyük değişiklik mi, tarama hatası mı? |
| Bilinmeyen ülke kodu | Ülke tablosunda olmayan bir kod geldi | Discover: `unknown_country_codes_added` → kodlar; ülke tablosuna ad ekle |
| Web girişi kilitlendi | 5 yanlış şifre | Sen değilsen: bu bilgisayarda başka biri deniyor |
| Collector sessiz (kapalı kurulu) | Collector 7 saattir log yazmadı | `docker compose ps collector`, `logs collector` |

## 6. Sürüm yayımlama

```powershell
git switch main
git pull
git tag v1.0.0
git push origin v1.0.0
```

GitHub Actions'ta "Images" iş akışı beş imajı build eder, tarar ve `1.0.0`, `1.0` ve
`latest` etiketleriyle `ghcr.io/serdarkafali/interpol-monitor-*`'a gönderir (ADR 0019).
Sürüm numarası: `MAJOR.MINOR.PATCH` — geriye uyumsuz değişiklik MAJOR, yeni özellik
MINOR, düzeltme PATCH.

**Geri dönmek:** `$env:IMAGE_TAG="1.0.0"` ve release compose ile `up -d --no-build`.
Veritabanı şeması geri dönmez; sürüm yükseltmeden önce yedek al.

## 7. Güvenlik taraması (elle, ayda bir)

CI her PR'da tarar (ADR 0018, 0019). Elle:

```powershell
uv export --all-packages --frozen --no-hashes --no-emit-workspace --format requirements-txt --output-file requirements-audit.txt
uvx pip-audit==2.10.1 --requirement requirements-audit.txt --no-deps --disable-pip
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock aquasec/trivy:0.69.1 image --severity HIGH,CRITICAL --ignore-unfixed interpol-monitor-web
```

Trivy açık bulursa: imajları yeniden build et (`docker compose build --pull`), Debian
güncellemeleri gelir.
