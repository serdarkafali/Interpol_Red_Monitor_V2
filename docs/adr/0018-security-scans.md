# ADR 0018: Güvenlik taraması ve imajlara Debian güvenlik güncellemeleri

- **Durum:** Kabul edildi
- **Tarih:** 2026-11-30
- **Karar verenler:** Serdar Kafalı
- **İlişkili:** ADR 0017 (kaynak sınırları), `docs/failure-drills.md`

## Bağlam

Faz 8'de bilinen güvenlik açıklarını iki yerde aradık:

| Ne | Araç | Sonuç (2026-11-30) |
|---|---|---|
| Python kütüphaneleri (`uv.lock`; servislerin 133, geliştirme araçlarıyla 251 paketi) | `pip-audit` | Bilinen açık yok |
| Docker imajlarının işletim sistemi paketleri (Debian 13) | Trivy, yalnızca HIGH/CRITICAL ve düzeltmesi çıkmış olanlar | `interpol-monitor-web`'de 1 HIGH: `libzstd1` CVE-2026-124851, Debian'da `1.5.7+dfsg-1+deb13u1` ile düzeltilmiş |

Açık bizim kodumuzda değil, imajların temeli olan `python:3.12-slim`'in içindeki bir
Debian paketinde. Debian düzeltmeyi yayımlamış, ama `python:3.12-slim` imajı henüz
yeniden yapılmamış. Dört servis aynı temel imajı kullandığı için hepsinde aynı paket var.

Servisler zaten root olmayan kendi kullanıcılarıyla çalışıyor (`USER`).

## Karar

- Beş Dockerfile'ın (dört servis + `libs/db/Dockerfile`, migrate adımı; sonradan, Faz 9'da fark edildi) çalışma aşamasına (runtime stage) `apt-get update && apt-get
  upgrade` eklendi: imaj her yapıldığında, temel imajdan sonra yayımlanmış Debian güvenlik
  düzeltmeleri de kurulur. apt'nin indirdiği liste dosyaları aynı adımda silinir (imaj
  büyümesin).
- Taramalar elle tekrarlanır (yeni bağımlılık eklendiğinde ya da ayda bir):

  ```powershell
  # Python kütüphaneleri
  uv export --all-packages --frozen --no-hashes --no-emit-workspace --format requirements-txt > requirements-audit.txt
  uvx pip-audit -r requirements-audit.txt --no-deps --disable-pip
  # Docker imajları (her servis için)
  docker run --rm -v /var/run/docker.sock:/var/run/docker.sock aquasec/trivy:0.69.1 image --severity HIGH,CRITICAL --ignore-unfixed interpol-monitor-web
  ```

## Düşünülen seçenekler

**Temel imajın yenisini beklemek.** Kod değişmez, ama açık o güne kadar imajda kalır ve
ne zaman düzeleceği bizim elimizde değil. Reddedildi.

**Temel imajı sabit bir özetle (digest) sabitlemek.** Her yapı aynı sonucu verir, ama
güvenlik düzeltmeleri de kendiliğinden gelmez; elle güncellemek gerekir. Bu proje için
düzeltmelerin gelmesi daha önemli. Reddedildi (bedeli aşağıda).

**Daha küçük bir temel imaj (distroless, Alpine).** Daha az paket, daha az açık; ama
OpenCV ve psycopg gibi derlenmiş paketlerle uyum riski ve büyük bir değişiklik. Şimdilik
reddedildi.

**Taramayı CI'a eklemek.** Faz 9'da yapıldı: `pip-audit` her PR'da (ci.yml), Trivy her
imaj build'inde (images.yml, ADR 0019).

## Sonuçlar

Düzeltmesi çıkmış Debian açıkları imaj yeniden yapılınca kapanır. Bedeli: aynı Dockerfile
farklı günlerde biraz farklı paket sürümleri kurabilir (yapılar tam tekrarlanabilir
değil) ve imajı yapmak birkaç saniye uzar.
