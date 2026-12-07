# OpenClaw bellek uyumluluğu

Tek aktif karşılaştırma hedefi **OpenClaw v2026.12.4**. Uygulama bu sürümü `MemoryConfig(openclaw_version="v2026.12.4", ...)` ile seçer. Varsayılan sürüm v2026.9.9’dur. Oturum geçmişi, yeniden başlatma ve sıkıştırma için bu hedefle alınan sonuçlar ayrı kaydedilir. Aşağıdaki önceki SDK ve v2026.12.3 ölçümleri kendi sürümlerine aittir. [v2026.12.4 ölçümü](openclaw-2026-12-4.md)

## Aktif hedefte ölçülen davranışlar

**v2026.12.4 ile 8 gözlemin 7’si eşleşti.** Dallanmış geçmiş, örtüşen okumalar, yeniden açılış ve sıkıştırma kayıtları karşılaştırıldı. Sistem kaynaklı restart mesajıyla başlayan turda OpenClaw alt ajanın önceki sonucunu görünür tutuyor. SDK bu sonucu o turun bağlamından çıkarıyor. Sıradan takip mesajında iki taraf eşleşiyor. [Ölçüm ve tekrar çalıştırma](openclaw-2026-12-4.md)

## Önceki SDK ve v2026.12.3 kontrolleri

| Davranış | Durum | Nasıl kontrol edilir? |
| --- | --- | --- |
| Bir tercihi kaydet, uygulamayı kapat, tekrar bul | SDK’da doğrulandı | Temiz Python kurulumunda ikinci süreç gerçek SQLite araması yapar. Dönen dosyanın belirtilen satırlarında tercih yer alır. |
| Tercihi değiştir | SDK’da doğrulandı | Espresso tercihi matcha ile değiştirilir. Eski sözcük bulunmaz, yeni tercih kendi kaynağından okunur. |
| Bir tercihi unut | SDK’da doğrulandı | Yeni süreç silinen tercihi hem dosyada hem aramada kontrol eder. Ayrı olarak kaydedilen hobi okunabilir kalır. Bu kontrol tek bir kalıcı not girdisini kapsar. |
| İki kullanıcının notlarını ayır | SDK’da doğrulandı | Uygulama iki kullanıcıya ayrı çalışma alanı verir. İki kullanıcı da kendi kayıtlarını bulur. Diğerinin ayırt edici sözcükleri sonuç vermez. |
| Arama yolları, satır aralıkları ve indeks yayını | Belirtilen örneklerde OpenClaw ile karşılaştırıldı | Aralık ölçümünde belirli satırları okuyan 70 örneğin cevabı aynıydı. Tam dosya adı araması ve yarıda kesilen indeks yayını da karşılaştırıldı. |
| GPT yeni sohbette bellek aracını kullanır | Canlı testte doğrulandı | İlk ajan proje kod adını günlük nota yazdı. Boş sohbet geçmişiyle başlayan ikinci ajan, bellek aracıyla aynı nottan kod adını buldu ve doğru yanıtı verdi. |
| Şifrelerin model ve sohbet kaydında görünürlüğü | Bilinçli fark | Yapay şifre OpenClaw’ın Aralık sürümünde araç cevabından modele ve kayda geçti. SDK’nın maskeleme davranışı korunur. |
| İki sohbetin aynı anda kapanması | Kısmen karşılaştırıldı | İki not ve kaynakları saklandı. Hata sonrası toparlanmanın tamamı açık. |
| Paylaşılan profilde bakım ve sohbeti onarma | Bilinen fark | OpenClaw’ın onarımı birden çok kullanıcıya ulaşabiliyor. Hasarlı sohbetlerde modele giden mesajlar da farklı olabiliyor. |
| İlk açılış, büyük model istekleri ve indeks ayarları | Bilinen fark | Başlangıç şablonları, çok uzun bir konuşmada istek sayısı ve eksik model adı olan indekslerin açılması farklı davranabiliyor. |

7 Aralık 2026’da OpenRouter üzerinden `openai/gpt-4.1-mini` ile yapılan canlı testin sonucu `1 passed in 7.62s` oldu. Test, araç yanıtında hem `memory/2026-12-07.md` dosya yolunu hem de o çalıştırmada üretilen `orchid-560215` kod adını doğruladı. [Test edilen commit `d4512ac` ve test kodu](https://github.com/DorukhanArslan/memory-core/blob/d4512ac7c9ba5d2adee0f6af32d4ac495f8f0ac3/tests/integration/test_langgraph_agent_live.py#L37)

SDK kontrolleri yerel kelime araması kullanır. Kaynak satırları, yeniden başlatma ve kullanıcı ayrımı aynı çalıştırılabilir örnekte sınanır. Eski karşılaştırmada açık kalan her koşul Aralık raporunda izlenebilir. [Kurulabilir örnek](../examples/portable_memory.py) · [Canlı GPT kontrolü](../tests/integration/test_langgraph_agent_live.py) · [Aralık sürümünün karşılaştırmaları ve tüm açık koşullar](openclaw-2026-12-3-equivalence.md)

## Yeni bir OpenClaw sürümü geldiğinde

1. Son incelenen etiket ile yeni etiket arasındaki sürüm notlarını ve bellekle ilgili kod değişikliklerini gözden geçir. Yeni etiketi ve kaynak commit’ini kaydet.
2. Bu tabloda değişmeyen satırı ve son kanıtını koru. Değişen davranışın örneğini güncelle, eklenen özellik için bir satır aç, kaldırılan özelliğe son desteklenen sürümü yaz. Yeni sürümde henüz ölçülmemiş bir davranışı açık göster.
3. Etkilenen davranışı aynı girdilerle iki üründe çalıştır. Örneğin not adlandırma değiştiyse aynı anda kapanan iki sohbetin dosyalarını karşılaştır. Paylaşılan depolama veya indeks kodu değiştiyse kaydetme, yeniden açma ve kullanıcı ayrımı akışını da çalıştır. Sonucu ve hedef sürümü satıra işle.

**Geçmiş ölçümler.** Sabit Eylül listesinin sonucu 125/128, bu liste Aralık sürümüne uygulandığında sonuç 59/128 idi. Bu sayılar tarihsel ölçümlerdir. Yukarıdaki SDK akışının geçmesi ürünün bütün OpenClaw davranışlarıyla eşleştiğini göstermez. [Önceki takip sayfası](https://github.com/DorukhanArslan/memory-core/blob/55c3951f407bb941ff16ef8fd25e3a6f4503e6f5/docs/parity-completion-checklist.md) · [Sabit karşılaştırmanın ayrıntıları](full-equivalence-checklist.md)
