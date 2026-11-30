# ADR 0019: İmajları CI'da build etmek, taramak ve GHCR'ye yayımlamak (CD)

- **Durum:** Kabul edildi
- **Tarih:** 2026-11-30
- **Karar verenler:** Serdar Kafalı
- **İlişkili:** ADR 0018 (güvenlik taraması)

## Bağlam

CI (`ci.yml`) şimdiye kadar kodu test ediyordu ama hiçbir Docker imajını build etmiyordu.
Bir Dockerfile bozulsa (yanlış yol, silinmiş dosya) bunu ancak biri kendi makinesinde
`docker compose build` çalıştırınca görürdük. Ayrıca projeyi çalıştırmak isteyen herkes
beş imajı kendi makinesinde build etmek zorundaydı. Faz 8'deki imaj taraması da elle
yapılıyordu.

## Karar

Yeni bir iş akışı (workflow): `.github/workflows/images.yml`. Beş imaj (collector,
ingestor, face-worker, web, migrate) paralel, her biri kendi işinde:

| Olay | Ne olur | İmaj etiketleri |
|---|---|---|
| Pull request | Build + Trivy taraması; **yayımlanmaz** | `pr-<no>`, `sha-<commit>` (sadece runner'da) |
| `main`'e push (merge) | Build + tarama + GHCR'ye push | `main`, `sha-<commit>` |
| `v1.2.3` etiketi | Build + tarama + push | `1.2.3`, `1.2`, `latest` |

- **Kayıt yeri:** GitHub Container Registry, `ghcr.io/serdarkafali/interpol-monitor-<servis>`.
  Repo ile aynı yerde; giriş için GitHub'ın her çalışmada ürettiği geçici `GITHUB_TOKEN`
  yeter, ayrı bir şifre saklanmaz. İş akışının yetkisi en azda: `contents: read`,
  `packages: write`.
- **Önce tara, sonra yayımla:** İmaj önce runner'ın kendi Docker'ına build edilir (`load`),
  Trivy düzeltmesi çıkmış HIGH/CRITICAL bir açık bulursa iş durur ve hiçbir şey
  yayımlanmaz. Push adımı aynı katmanları önbellekten (GitHub Actions cache) alır, ikinci
  build saniyeler sürer.
- **Etiketleme:** `docker/metadata-action` olaydan etiketleri ve standart etiket bilgilerini
  (kaynak repo, commit, oluşturulma zamanı) üretir. `latest` sadece sürüm etiketinde
  ilerler; `main` her merge'de. Sürümler anlamsal sürümleme (semver) izler: `MAJOR.MINOR.PATCH`.
- **Yayımlanan imajı çalıştırmak:** `docker-compose.release.yml` beş servisin `image:`'ını
  GHCR'ye çevirir; `--no-build` ile yerel build atlanır, `IMAGE_TAG` sürümü seçer.
- **CI'a `pip-audit`:** `ci.yml`'e Python kütüphanelerinin taraması eklendi (ADR 0018).
- Faz 9'da fark edilen eksik: `libs/db/Dockerfile` (migrate) ADR 0018'deki Debian
  güncellemesini almamıştı; eklendi.

## Düşünülen seçenekler

**Docker Hub.** En bilinen kayıt yeri; ama ayrı hesap ve token saklamak gerekir, ücretsiz
planda çekme sınırı var. GHCR repo ile aynı yerde ve token'ı GitHub veriyor. Reddedildi.

**Her merge'de `latest`.** Basit; ama `latest` "son test edilmiş sürüm" yerine "son
merge" olur ve geri dönülecek sabit bir nokta kalmaz. Reddedildi: `latest` sürüm
etiketiyle, `main` her merge'le.

**Trivy için hazır GitHub Action.** Mümkün; ama `docker run aquasec/trivy:0.69.1` ile
yerelde kullandığımız komutun aynısı CI'da da çalışıyor, bir bağımlılık daha eklemiyoruz.

**Bir sunucuya otomatik dağıtım (deploy).** Projenin çalıştığı bir sunucu yok, yerel
bir bilgisayarda çalışıyor. CD burada "her sürümün hazır, taranmış, etiketli bir imajı
var" anlamına geliyor; o imajı bir sunucuya çekmek tek komut (`pull` + `up --no-build`).

## Sonuçlar

Her PR beş Dockerfile'ın hâlâ build edildiğini ve bilinen düzeltilebilir açık
içermediğini kanıtlar. Her sürümün değişmeyen bir imajı olur; bir sorun çıkarsa önceki
sürüme `IMAGE_TAG=1.0.0` ile dönülebilir.

Bedeli: her PR'da beş imaj build edilir (önbellekle birkaç dakika). GHCR'de paketler ilk
yayımlamada gizli (private) açılır; herkese açmak paket ayarlarından yapılır, gizli
kalırsa çekmek için `docker login ghcr.io` gerekir. İş akışı dosyaları bu oturumdaki
araçlarla repoya yazılamadığı için elle eklendi.
