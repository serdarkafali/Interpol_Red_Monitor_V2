# Proje özeti ve öğrenilenler

Interpol Red Notice Monitor V2, ilk sürümün (Flask + RabbitMQ + MinIO) baştan, üretim
düzeyi alışkanlıklarla yeniden yazılmış hâli. Bu belge projeyi birkaç dakikada anlatmak
ve yol boyunca öğrenilenleri tek yerde toplamak için.

## İki dakikada proje

Interpol'ün herkese açık Red Notice listesini düzenli tarayan, değişiklikleri yakalayan,
fotoğraflardaki yüzleri karşılaştıran ve sonuçları bir web arayüzünde gösteren, beş
servisli olay tabanlı bir sistem. collector listeyi tarayıp olayları Kafka'ya yazar,
ingestor bunları PostgreSQL'e idempotent olarak yazar, face-worker fotoğrafları indirip
yüzleri pgvector'de arar, web salt okunur bir kullanıcıyla sonuçları gösterir. Hepsi
Docker Compose'da çalışır; loglar ELK'de toplanır ve alarm üretir; her PR'da lint, tip
kontrolü, mimari kurallar, testler ve güvenlik taraması çalışır; imajlar taranıp GHCR'ye
yayımlanır.

## Sayılarla

| Ne | Kaç |
|---|---|
| Servis | 4 uzun çalışan (collector, ingestor, face-worker, web) + migrate |
| Ortak kütüphane | 3 (`contracts`, `db`, `observability`) |
| Mimari karar kaydı (ADR) | 19 |
| Pull request | ~89 |
| Kaynak kod (servisler + kütüphaneler) | ~6.500 satır Python |
| Test | ~435 (34 test dosyası; gerçek PostgreSQL, Kafka ve SeaweedFS container'larıyla) |
| Alarm kuralı | 10 |

## Zor problemler ve çözümleri

| Problem | Çözüm | ADR |
|---|---|---|
| API bir sorguda en fazla 160 sonuç veriyor, sayfalama güvenilmez; liste binlerce kayıt | Sorguyu cinsiyet → uyruk → yaş → kararı veren ülke → soyadı parçaları sırasıyla, her grup 160'ın altına inene kadar bölmek; her bölmede alt toplamları üst toplamla karşılaştırmak | 0006, 0007, 0009 |
| Bir kayıt listede görünmüyorsa gerçekten mi kalktı, yoksa tarama mı eksikti? | İki tam tarama kuralı; eksik okunan bölgede sadece o bölgenin kaldırmalarını bekletmek; toplu kaldırmada eşik | 0006, 0010 |
| Mesaj kaybetmeden ve çift yazmadan işlemek | En az bir kez teslim + commit'ten sonra offset + `ON CONFLICT` + içerik özeti; sırasız olaylar için zaman karşılaştırmaları | 0002, 0005, 0008 |
| Yüz karşılaştırma modeli: doğruluk mu, lisans mı? | 3 model aynı veriyle ölçüldü; ticari olmayan lisanslı en doğrusu (InsightFace) yerine açık lisanslı YuNet + SFace (bedeli ölçülüp yazıldı) | 0012 |
| Binlerce yüz vektöründe hızlı benzer arama | pgvector HNSW indeksi, kosinüs uzaklığı | 0012 |
| Kesintide sistem ne yapar? | Bilerek durdurma denemeleri: 3 sorun bulundu ve düzeltildi (500 yerine 503, Kafka log taşkını, Alembic'in logger'ları kapatması) | `failure-drills.md` |

## Öğrenilenler

**Mimari**
- Servisleri bir kuyrukla ayırmak, birinin yavaşlığını ya da çöküşünü diğerinden yalıtır.
- "En az bir kez" teslimin bedeli idempotent yazmaktır; ikisi birlikte düşünülmeli.
- İşi kuyruktan değil veritabanından seçmek (face-worker) bazen daha basittir: yarış yok,
  yeniden deneme bedava.
- Her kararı bir ADR'ye yazmak, aylar sonra "neden böyle?" sorusunu cevaplıyor.

**Veri ve doğruluk**
- Bir dış API'ye güvenmeden önce ölçmek gerekir: 160 sınırı, filtrelerin gerçek davranışı
  ve sayfalama probe betikleriyle ölçüldü, varsayılmadı.
- Silme gibi geri alınamaz kararlar, eksik bilgiyle asla verilmemeli.
- Bilgiyi bir kez, doğru yerde üretmek (veritabanı tetikleyicisi) ikinci bir kopyayı senkron
  tutmaktan güvenlidir.

**İşletim**
- Log seviyesi bir anlam taşır: `error` bir insanı çağırır. Kesinti `warning`'dir ve ayrı
  alarmı vardır.
- Sınır koymadan önce ölç (`docker stats`), koyduktan sonra tekrar ölç.
- Denenmemiş yedek, yedek değildir.
- Her ağ çağrısının bir zaman aşımı olmalı: zaman aşımı olmayan bir veritabanı bağlantısı
  sayfayı sonsuza kadar bekletti (Faz 6).

**Güvenlik**
- Şifre saklanmaz, yavaş bir özeti saklanır. Oturum anahtarı rastgele olmalı ve sunucu
  tarafında iptal edilebilmeli.
- Kodumuz imajın küçük bir parçası; açık çoğu zaman başkasının paketindedir. Tarama
  düzenli ve otomatik olmalı.
- En az yetki her katmanda: veritabanı kullanıcısı, log yazıcısı, container kullanıcısı,
  CI yetkisi.

**Test ve CI**
- CI'da düşen, yerelde geçen bir testte ilk soru: iki ortamda hangi testler farklı çalışıyor?
- Gerçek bağımlılıklarla test (testcontainers) sahte nesnelerin kaçırdığı hataları yakalar.
- Mimari kurallar da test edilebilir (import-linter); deptry kullanılmayan ya da listede
  olmayan bağımlılığı yakalar.

## Sonraki adımlar

1. Gerçek veriye geçiş (`COLLECTOR_DRY_RUN=false`) ve `LIMIT 10` ile 0,443 eşiğinin gerçek
   veriyle ölçülmesi.
2. Silinen kayıtların 50 gün sonra otomatik temizlenmesi (ADR 0004).
3. Sunucuya taşınırsa: HTTPS'li bir proxy, `WEB_COOKIE_SECURE=true`, ortak oturum deposu.
4. Yük artarsa: birden çok face-worker (`SKIP LOCKED`), Kafka'da daha çok bölüm.
