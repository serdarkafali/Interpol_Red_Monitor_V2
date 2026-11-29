# ADR 0014: Verisi değişen kaydın kartı listede kırmızı yanar

- **Durum:** Kabul edildi
- **Tarih:** 2026-11-29
- **Karar verenler:** Serdar Kafalı
- **İlişkili:** ADR 0004 (`updated_at` tetikleyicisi), ADR 0008 (ingestor), ADR 0013 (web
  arayüzü)

## Bağlam

Faz 7'ye başlarken "bir kaydın verisi değiştiğinde bunu nasıl fark ederiz?" sorusu
konuşuldu. İlk proje (V1) bunu arayüzde çözüyordu: verisi değişen kaydın profili kırmızı
yanıyordu. İstenen bu davranış; mesaj ya da e-posta gönderen bir bildirim değil.

İsteğin sınırları:

- Yalnızca "bu kaydın verisi değişti" bilgisi yeterli; **hangi alanın değiştiği
  gösterilmeyecek** (hem gerekmiyor hem eski/yeni değer kişisel veri sayılır).
- Kırmızı kalma süresi **20 dakika**.
- Kayıtlara yeni bir şey yazılmayacak, ingestor'a dokunulmayacak.

Gereken bilgi zaten veritabanında: `notices.updated_at`. ADR 0004'teki
`notices_set_updated_at` tetikleyicisi bu sütunu yalnızca kaydın **içeriği** değişince
günceller; collector'ın kaydı yeniden görmesi (`last_seen_at`) onu oynatmaz.

## Karar

Liste sayfasında bir kart, şu iki şart birlikte doğruysa kırmızı çizilir:

1. `updated_at > created_at`: yeni eklenen kaydın `updated_at` değeri `created_at` ile
   aynıdır, yani yeni kayıt "değişmiş" sayılmaz (ilk yükleme sırasında binlerce kart
   kırmızı olmasın).
2. `updated_at > now() - 20 dakika`.

Hesap **veritabanı tarafında**, kartları getiren aynı sorguda yapılır
(`NoticeCard.recently_changed`). `now()` aramanın başladığı andır; aynı arama içindeki
bütün kartlar aynı ölçüyle değerlendirilir (`REPEATABLE READ`, ADR 0013). Süre
`queries.py` içinde `RECENTLY_CHANGED_FOR` sabitidir.

Kart kırmızı çerçeve ve açık kırmızı zemin alır, altında "Verisi güncellendi" yazar.
Sayfalar `no-store` ile gönderildiği için (ADR 0013) tarayıcı eski görünümü saklamaz;
sayfa yenilenince 20 dakika dolmuş kartlar normale döner.

## Değerlendirilen alternatifler

**Sen açana kadar kırmızı kalsın.** Hangi kaydın görüldüğünü saklamak için bir tablo ve
"kim neyi gördü" bilgisi gerekir; tek kullanıcılı araç için fazla. Süreye bağlı çözüm
istenen davranışı veriyor. Şimdilik reddedildi.

**"Yalnızca değişenler" filtresi.** Sol bara bir tik kutusu daha demek; istenmedi, sonraya
bırakıldı.

**Mesaj ya da e-posta bildirimi.** İstenen bu değil; ayrıca log toplama ve bildirim
altyapısı gerektirir (Faz 7'nin ayrı konusu). Reddedildi.

**Hangi alanın değiştiğini kaydetmek (`changed_fields`).** Ingestor'ın eski kaydı okuyup
karşılaştırmasını gerektirir ve istenmedi. Reddedildi.

**Ingestor'ın bir "değişti" olayı yayınlaması.** Doğru bir yol olabilir ama `updated_at`
bu bilgiyi zaten taşıyor; yeni bir olay türü ve yeni bir tüketici gereksiz karmaşıklık.
Reddedildi.

## Sonuçlar

Verisi değişen kaydı listede tek bakışta görmek için yeni servis, yeni tablo ya da yeni
olay gerekmedi; web servisinin sorgusuna bir sütun ve şablona bir sınıf eklendi.

Kabul edilen bedeller:

- Değişiklik 20 dakika geçince görünmez olur; o sırada sayfaya bakılmadıysa fark edilmez.
  Bu, "bildirim" değil "göz önünde duran işaret" olarak kabul edildi.
- `updated_at` tetikleyicisi her içerik değişikliğini sayar; Interpol'ün bir alanı toplu
  düzeltmesi bir anda çok kartı kırmızı yapabilir.
- Yalnızca liste sayfası işaretlenir; detay sayfasında ayrı bir uyarı yok.

## Doğrulama

`test_web_queries.py`: 5 dakika önce değişen kart kırmızı, 30 dakika önce değişen değil;
yeni eklenen kayıt kırmızı değil; gerçek veritabanında `last_seen_at` güncellemesi kartı
kırmızı yapmıyor, içerik güncellemesi yapıyor. `test_web_routes.py`: kırmızı kartın HTML'i
`card changed` sınıfını ve "Verisi güncellendi" yazısını taşıyor, diğeri taşımıyor.
