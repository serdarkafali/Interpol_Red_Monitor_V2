# ADR 0017: Servislere bellek ve CPU sınırı

- **Durum:** Kabul edildi
- **Tarih:** 2026-11-30
- **Karar verenler:** Serdar Kafalı
- **İlişkili:** ADR 0015 (ELK'nin sınırları)

## Bağlam

ELK dışındaki servislerin bellek sınırı yoktu. Biri bellek sızdırırsa (ya da çok büyük
bir fotoğrafı açarsa) bütün bilgisayarın belleğini tüketip diğer servisleri ve
bilgisayarı yavaşlatabilirdi. Ölçüm (`docker stats`, servisler boştayken, 2026-11-30):

| Servis | Ölçülen | Not |
|---|---|---|
| postgres | ~70 MB | |
| kafka | ~1 GB | Java'nın varsayılan heap'i 1 GB |
| ingestor | ~60 MB | |
| face-worker | ~170 MB | iki yüz modeli yüklü |
| web | ~110 MB | |
| seaweedfs | ~150 MB | |
| elasticsearch | ~1 GB / 1 GB | sınırın %99'unda |

## Karar

Her uzun çalışan servise ölçülenin birkaç katı bir bellek sınırı (`mem_limit`):

| Servis | Sınır |
|---|---|
| postgres, seaweedfs, face-worker | 1 GB |
| kafka | 2 GB (1 GB heap + sağlık kontrolünün her 10 sn'de açtığı küçük Java süreci) |
| collector, ingestor, web | 512 MB |
| elasticsearch | 1 GB → 1,5 GB (heap 512 MB kaldı; Lucene heap dışında da bellek kullanır) |

- face-worker'a ayrıca en fazla **2 CPU çekirdeği** (`cpus: 2.0`): yüz bulma işlemciyi
  yoğun kullanır, bilgisayarın tamamını yavaşlatmasın.
- Sınırı aşan servisi Docker durdurur (OOM kill). Bu yüzden `restart: unless-stopped`
  olmayan postgres ve kafka'ya da eklendi: durdurulan servis yeniden başlar.
- Sınırlar boştaki ölçüme göre konuldu. Gerçek veriyle iş yükü altında yeniden
  ölçülecek (Faz 8 gerçek veri değerlendirmesi).

## Düşünülen seçenekler

**Sınır koymamak.** Basit, ama bir servisin sorunu bütün sistemi etkiler. Reddedildi.

**Dar sınırlar (ölçülenin hemen üstü).** Bellek kullanımı yük altında artar (büyük
fotoğraf, çok sayıda filtre); servis sık sık öldürülürdü. Reddedildi.

**Kafka'nın heap'ini küçültmek (`KAFKA_HEAP_OPTS`).** Bellek kazandırır, ama aynı değişken
sağlık kontrolünün Java sürecine de geçer ve iki süreç aynı büyük heap'i ister. Bu veri
boyutunda gerek yok. Reddedildi.

## Sonuçlar

Bir servisin bellek sorunu yalnızca o servisi etkiler; Docker onu yeniden başlatır.
Bedeli: sınır gerçek ihtiyacın altında kalırsa servis tekrar tekrar yeniden başlar
(`docker compose ps`'te "Restarting"); o zaman sınır ölçülerek büyütülür. postgres ve
kafka artık Docker açılınca kendiliğinden başlar (`docker compose stop` ile
durdurulmadıysa).
