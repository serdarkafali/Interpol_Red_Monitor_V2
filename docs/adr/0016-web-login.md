# ADR 0016: Web arayüzüne giriş sayfası, oturum ve yanlış deneme kilidi

- **Durum:** Kabul edildi
- **Tarih:** 2026-11-30
- **Karar verenler:** Serdar Kafalı
- **İlişkili:** ADR 0013 (web arayüzü; HTTP Basic girişin yerini alır), ADR 0015
  (alarmlar)

## Bağlam

ADR 0013'te web arayüzünü HTTP Basic ile korumuştuk: tarayıcı kendi küçük penceresinde
kullanıcı adı ve şifre sorar, sonra bunları **her istekte** yeniden gönderir. Bunun Faz 8'e
bırakılan eksikleri:

| Eksik | Sonucu |
|---|---|
| Şifre `.env`'de düz yazılı | Dosyayı gören şifreyi de görür |
| Yanlış deneme sınırı yok | Saniyede yüzlerce şifre denenebilir |
| Çıkış yok | Tarayıcı kapanana kadar içeride kalınır |
| Şifre her istekle gider | Giriş bilgisi sürekli dolaşır |
| Şifre yalnızca ASCII olabilir | Tarayıcı Basic şifresini ASCII çözer; ş, ğ kullanılamaz |

Arayüzü tek bir kişi (proje sahibi) kullanıyor ve kullanmaya devam edecek.

## Karar

Tek kullanıcılı, kendi giriş sayfamız:

- **Giriş sayfası** (`/login`): form; doğruysa istenen sayfaya döner. Giriş yapmamış
  biri her sayfadan ve fotoğraftan buraya yönlendirilir (`303`), adres `next` ile korunur.
  `next` yalnızca bu sitenin bir yolu olabilir (`//başka-site` reddedilir).
- **Şifre özeti:** `.env`'de şifre değil `WEB_PASSWORD_HASH` durur. `uv run
  interpol-web-hash-password` şifreyi iki kez sorar ve satırı yazar. Algoritma scrypt
  (Python'un kendi kütüphanesinde; ek paket yok): bilerek yavaş ve bellek isteyen bir
  özet, çalınan özetten şifre tahminini pahalı yapar. Biçim `scrypt:N:r:p:tuz:özet`;
  `$` kullanılmaz çünkü Docker Compose onu değişken sanır. Yanlış yazılmış özet servisi
  açılışta durdurur.
- **Oturum:** girişte 256 bitlik rastgele bir anahtar üretilir, tarayıcıya çerezle
  (cookie) verilir; anahtarın ne anlama geldiği yalnızca sunucunun **belleğinde**
  bilinir. Çerez `HttpOnly` (sayfa betikleri okuyamaz), `SameSite=Strict` (başka bir site
  tarayıcıya bu çerezi gönderttiremez; CSRF'e karşı) ve süresizdir (tarayıcı kapanınca
  silinir). Oturum 30 dk işlem yapılmazsa ve her durumda 12 saatte biter.
- **Çıkış** (`POST /logout`): oturum sunucuda silinir; çerezin bir kopyası da artık
  işe yaramaz. Bağlantı değil form: başka bir sayfa ya da resim kullanıcıyı çıkaramaz.
- **Yanlış deneme kilidi:** art arda 5 yanlış girişten sonra 5 dk boyunca doğru şifre
  dahil her giriş reddedilir; kilit sürerken şifreye bakılmaz ve kilit uzamaz. Kilit `login_locked` olarak loglanır ve Kibana'da
  alarm verir (ADR 0015).
- **Post/Redirect/Get:** yanlış ya da kilitli bir deneme hata sayfasını doğrudan
  göstermez, giriş sayfasına yönlendirir (`303`). Böylece sayfayı yenilemek formu (ve
  şifreyi) yeniden göndermez; tarayıcı "form yeniden gönderilsin mi?" diye sormaz.
- **Loglar:** `login_succeeded`, `login_failed`, `login_locked`, `logout`. Denenen
  kullanıcı adı loglanmaz: insanlar bazen şifreyi o kutuya yazar.
- Kullanıcı adı ve şifre her seferinde birlikte kontrol edilir ve sabit sürede
  karşılaştırılır; cevap süresi hangisinin yanlış olduğunu ele vermez.
- Ayarlar `WEB_SESSION_IDLE_MINUTES`, `WEB_SESSION_MAX_HOURS`, `WEB_LOGIN_MAX_FAILURES`,
  `WEB_LOGIN_LOCKOUT_MINUTES`, `WEB_COOKIE_SECURE` ile değiştirilebilir.

## Düşünülen seçenekler

**Basic'te kalmak.** En az kod, ama yukarıdaki eksiklerin hiçbiri kapanmaz. Reddedildi.

**İmzalı çerez (oturum bilgisi çerezin içinde, sunucuda hiçbir şey yok).** Sunucu
yeniden başlayınca oturum kaybolmaz; ama çıkış çerezi yalnızca tarayıcıdan siler,
kopyası süresi dolana kadar çalışır ve imza için ayrıca bir gizli anahtar saklamak
gerekir. Reddedildi.

**bcrypt/argon2 paketi.** Daha yaygın, ama bir paket daha; scrypt standart kütüphanede
ve aynı işi görüyor. Reddedildi.

**Hazır kimlik sistemi (Keycloak, OAuth ile Google girişi).** Tek kullanıcı için çok
büyük; ayrı servis ve dışarıya bağımlılık. Reddedildi.

## Çok kullanıcı olsaydı ne değişirdi

Bilerek yapılmadı, ama tasarım buna nasıl genişler:

| Konu | Şimdi (tek kullanıcı) | Çok kullanıcıda |
|---|---|---|
| Kullanıcılar | `.env`'de bir ad ve bir özet | Veritabanında `users` tablosu (ad, özet, rol, aktif mi) |
| Yetki | Giren her şeyi görür | Roller (örn. yalnızca liste görür / fotoğrafları görür / yönetici); her sayfada rol kontrolü |
| Oturumlar | Web sürecinin belleğinde; yeniden başlayınca kapanır | Ortak bir yerde (veritabanı ya da Redis): birden çok web süreci aynı oturumu bilir; bir kullanıcının oturumları tek tek kapatılabilir |
| Yanlış deneme kilidi | Herkes için tek sayaç | Kullanıcı başına ve IP adresi başına ayrı sayaç; yoksa biri yanlış deneyerek herkesi kilitler |
| Kayıt (audit) | Gerekmiyor | Kimin hangi kaydı, ne zaman açtığı ayrı bir kayıtta tutulur (kişisel veri için hesap verebilirlik) |
| Şifre yönetimi | Sahibi `.env`'deki özeti değiştirir | Yönetici kullanıcı ekler/kapatır; ilk girişte şifre değiştirme, şifre sıfırlama |
| Ek koruma | — | İki adımlı doğrulama (TOTP), HTTPS zorunlu (`WEB_COOKIE_SECURE=true`) |

## Sonuçlar

Şifre hiçbir yerde düz durmaz, deneme yanılma 5 denemede durur, çıkış gerçekten
çıkarır, şifrede Türkçe harf kullanılabilir. Kilit Kibana'da alarm verir.

Kabul edilen bedeller: web servisi yeniden başlayınca yeniden giriş gerekir; kilit tek
sayaç olduğu için birisi bilerek yanlış deneyerek sahibini 5 dk dışarıda bırakabilir
(port yalnızca `127.0.0.1`'e açık olduğu için bunu ancak bu bilgisayardaki biri yapabilir);
çerez HTTPS olmadan gider (yalnızca bu bilgisayar içinde, ağa çıkmadan).
