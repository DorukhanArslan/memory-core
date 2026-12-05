# OpenClaw bellek eşdeğerliği

**Aralık sürümü · 59/128 doğrulandı, 69 koşul açık.** OpenClaw `v2026.12.3` ve Python SDK `f5d02637` karşılaştırıldı. [Ölçüm raporu](comparison.json)

1.674 kayıtlı örneğin 919 tanesi çalıştırıldı. 899 örnek eşleşti, 1 örnekte fark görüldü, 19 örnekte karşılaştırma engellendi. 755 örnek henüz çalıştırılmadı.

Eylül sürümünün ayrı sonucu **125/128** (`v2026.9.9`). Aralık puanı yukarıdaki sürümde yeniden ölçülen koşullardan oluşur. [Eylül ölçümü](https://github.com/DorukhanArslan/memory-core/actions/runs/46170496898)

| Durum | Koşul | Anlamı |
|---|---:|---|
| Geçti | 59 | Gerekli karşılaştırmalar geçti. |
| Fark var | 1 | Karşılaştırılan örneklerde en az bir davranış farklı çıktı. |
| Engelli | 0 | Gerekli kanıt veya ölçüm koşulu sağlanamadı. |
| Ölçülmedi | 68 | Birleşik koşuda bu koşul henüz ölçülmedi. |

## Sabit listeyle 128'e ulaşılabilir mi?

Sabit Eylül kabul kurallarının en az **25 ayrı koşulu** Aralık sürümünde gözlenen davranışla çelişiyor. Aynı sürüm ve kurallarla ulaşılabilecek üst sınır **103/128**. Birleşik ölçümde doğrulanmış puan **59/128**. Aşağıdaki tabloda ilk 14 koşul yer alıyor. [Sonraki beş koşul](ek-kosullar.md) · [Son altı koşul ve tavan hesabı](after-57/sabit-ust-sinir.md)

| Konu | Etkilenen koşul | Aynı örnekte gözlenen davranış |
|---|---:|---|
| Arama dizinini tanıma | 2 | Modeli eksik eski kayıtta Aralık sürümü hata verdi. Ayrı bir örnekte iki sistem de eski dizini onardı ve notu buldu. Eylül kuralı aramayı reddedip dizini olduğu gibi bırakmayı istiyor. [Eksik model](index-identity-after-upgrade.json) · [Dizin onarımı](index-identity-boundary.json) |
| Önceden hesaplanan metin vektörleri | 2 | Aynı not yerindeyken geçici önbellek açılıp kapatıldı. Aralık sürümü sekiz adım boyunca bu önbelleğe hiç satır yazmadı. Her iki koşul da bu örnekte en az bir satır istiyor. [Deneme](cache-disable-reopen.json) · [Kural](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/embedding_cache_lifecycle_evidence.py#L401) |
| Bakım günlüğünde kaynak gösterme | 2 | Aynı cümle notta iki kez geçiyor. Aralık sürümü kalıcı kayıtta ve günlükte 7. satırdaki kopyayı seçti. İki koşulun ortak örneği 3. satırı istiyor. [Kayıt, kaynak satırları ve kurallar](rem-selected-source.json) |
| Hatalı aramayı yeniden deneme | 2 | Ayar değişince eski örnek ikinci aramanın başlamasını bekliyor. Aralık sürümü ilk hatayı yeniden gösterdi. [İstekler ve sonuçları](search-retries.json) · [Kural](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/deadline_contract.py#L160) |
| Yarım kalan aramadan toparlanma | 2 | Kısmi sonuç geri çekilip arama zaman aşımına uğradı. Aralık sürümü bir sonraki aramada sağlayıcıya tekrar sordu. Kayıtlı örnek ilk hatanın yeniden kullanılmasını istiyor. [İstekler ve sonuçları](search-retries.json) · [Kural](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/deadline_contract.py#L198) |
| Özetlenmiş bir sohbete devam etme | 2 | Bir örnekte Aralık sürümü kullanıcının son mesajından sonra modele saat bilgisini gönderdi. Eski kural, son mesajın kullanıcıdan gelmesini istiyor. İkinci örnekte Aralık sürümü bekleyen soruyla yeni soruyu ayrı iletti. Eski kural bunların tek mesajda birleşmesini istiyor. [İki istek ve özgün kuralların sonuçları](resumed-message-rules.json) |
| Bakım günlüğüne yazma | 2 | Günlüğün metni ve kaynakları aynı çıktı. Aralık sürümü yazanları bellekte sıraya alıyor. İki eski koşul bu sıranın veritabanında da kayda alınıp silinmesini istiyor. [Günlük çıktısı](diary.json) · [Kayıt ve kural](diary-storage-rule.json) |

## Birleşik ölçümde fark veya engel görülen koşullar

- **Sohbetten hatırlanacak metni seçme.** Araç çıktıları, hatalı ve yinelenen mesajlar · 79 kayıtlı örnek, 1 örnekte fark.

## Bozuk bellek kayıtlarını onarma

Dokuz kayıtlı örneğin yedisi bellek kayıtlarını, ikisi arama dizinini sınadı. İki sistemin onarım sonuçları ve işlemden sonra diskte kalan kayıtlar eşleşti. [Önceki 57 puan](run-57.json) · [Birleşik ölçüm](comparison.json)

## Sohbet ne zaman günlük not hazırlıyor?

Eski biçimde kaydedilen kullanım sayacı iki sistemde de tek başına not hazırlatmadı. Güncel kullanım bilgisi veya yeterince büyümüş bir sohbet hazırlığı başlatabildi. 55 kayıtlı senaryoda kararlar eşleşti. Aynı örnek bazı durumlarda iki koşulu da sınadığı için 39 sonuç ve 32 sınır örneği birlikte iki puan getirdi. Güncel sayaçla yapılan ilave denemede üç başarısız girişimden sonra iki sistem de durdu ve yeni döngüde yeniden denedi. Koşullara hiç atanmamış 19 yardımcı örnek, Aralık sürümünde kaldırılan bir işlevi doğrudan çağırdığı için ölçülemedi. [Önceki 55 puan](run-55.json) · [Kalan işlerin tek tek durumu](acik-kosullar.md)

## Unutulan sohbet yeniden açılınca

55 puanlık ölçümde geçen koşul, silme işleminden sonra hangi sohbetin tekrar kullanılabileceğini sınadı. A ve B önce birlikte kullanılabiliyordu. Önizleme bunu değiştirmedi. A unutulup kayıtlar aynı işlemde yeniden açıldığında iki sistem de A’yı dışarıda bıraktı. B her aşamada kullanılabildi. [Birleşik ölçüm](comparison.json)

## Ayrı denemelerde görülenler

Bunlar birleşik koşudan ayrı ölçüldü. Tablodaki puanlar doğrudan birleşik rapordan gelir.

- **Sohbeti sıfırlarken not alma.** İki sohbet birlikte kapanınca iki not da doğru kaynağıyla kaldı. Dosyayı yazan parça önceden dolu hedefi reddetti. Kayıt hatasını sınayan örnek, Aralık sürümünde yazmayı yapan bağlantıya ulaşamadı. [Deneme kaydı](https://github.com/DorukhanArslan/memory-core/tree/fb7022abd2fc6559826d10a0d1b6c5ba34c13b46/independent-review/december-2026)
- **Gizli bilgileri maskeleme.** Deneme şifresi OpenClaw’da modele iletilen araç çıktısında ve sohbet kaydında göründü. SDK aynı metni maskeledi. [Deneme kaydı](https://github.com/DorukhanArslan/memory-core/blob/fb7022abd2fc6559826d10a0d1b6c5ba34c13b46/independent-review/december-2026/redaction.json)
- **Düzenli kontrolün çalışma notu.** Ortak profilde OpenClaw’ın onarımı iki asistanın notlarını taşıdı. SDK seçilen asistanın notlarını taşıdı. Depolama ve taşıma sonuçları 39 örneğin 24’ünde eşleşti. [Deneme kaydı](https://github.com/DorukhanArslan/memory-core/blob/fb7022abd2fc6559826d10a0d1b6c5ba34c13b46/independent-review/december-2026/heartbeat.zip)
- **Zamanlanmış bellek işleri.** Yedi zaman adımında dört görev doğru notları okudu. OpenClaw görevi doğrudan sohbete gönderdi. SDK her iş için bir düzenli kontrol bildirimi gönderdi. [Deneme kaydı](https://github.com/DorukhanArslan/memory-core/blob/d3e28e64f86620481de20050d7d7bacb7fdd5c92/independent-review/december-2026/scheduled-jobs.json)
- **Sohbetten not almayı planlama.** Aralık sürümü, model veya talimat seçen dokuz eski ayarı reddetti. Komut satırında denenen iki özel ayarla SDK işlemi tamamladı. [Deneme kaydı](https://github.com/DorukhanArslan/memory-core/blob/d3e28e64f86620481de20050d7d7bacb7fdd5c92/independent-review/december-2026/flush-plan.zip)
- **Arama dizininin doğru ayara ait olması.** Dizinin hangi ayarlara ait olduğunu sınayan 79 örnekten 76’sı eşleşti. Modeli belirtilmemiş üç kayıtta OpenClaw işlemi hatayla durdurdu. SDK sorunu bildiren bir sonuç döndürdü. [Deneme kaydı](https://github.com/DorukhanArslan/memory-core/blob/098a940c319bdb92a60fb31d83166387bd8a2111/independent-review/december-2026/index-identity-after-upgrade.json)
- **Yeni sohbette eski bilgiyi hatırlama.** Dört örnekte yanıtlar ve okunan notlar eşleşti. Üçünde OpenClaw arama dizininin güncellenmeyi beklediğini bildirdi. Dördüncüde aynı örneğin iki koşusu farklı uyarı durumları verdi. Eski koşul sıcak aramada hiç uyarı olmamasını istiyor. [Deneme kaydı](https://github.com/DorukhanArslan/memory-core/blob/92c8c75b22ad3f0d8d191e438962415b82e95d95/independent-review/december-2026/restart-dec3-comparison.json)
- **Arama dizininin doğru ayara ait olması.** Eski arama dizinini açan iki sistem de dizini onardı ve notu buldu. Özgün koşul aynı örnekte aramanın reddedilmesini ve dizinin değişmeden kalmasını istiyor. [Deneme kaydı](https://github.com/DorukhanArslan/memory-core/blob/92c8c75b22ad3f0d8d191e438962415b82e95d95/independent-review/december-2026/index-identity-boundary.json)
- **Önceden hesaplanan metin vektörleri.** Aynı not yerindeyken önbellek kapatılıp açıldı. Sekiz adımda OpenClaw notu modele bir kez gönderdi, SDK dört kez gönderdi. OpenClaw’ın geçici önbelleği sekiz adımda da boştu. Eski koşul bu örnekte önbelleğin en az bir kez dolmasını istiyor. [Deneme kaydı](https://github.com/DorukhanArslan/memory-core/blob/92c8c75b22ad3f0d8d191e438962415b82e95d95/independent-review/december-2026/cache-disable-reopen.json)
- **Düzenli kontrolün ne zaman çalışacağı.** Aralık sürümündeki yeni zamanlayıcı sırası gelen iki işi çalıştırdı ve yarının işini bekletti. SDK düzenli kontrol için eski ayarı kabul ediyor. [Deneme kaydı](https://github.com/DorukhanArslan/memory-core/blob/92c8c75b22ad3f0d8d191e438962415b82e95d95/independent-review/december-2026/turn-runner.json)
- **Düzenli kontrolün ne zaman çalışacağı.** İki düzenli kontrol arasındaki sıradan sohbet eski biçimdeki sayacı kullanıyor. OpenClaw bu durumda not yazmayı atlıyor. Sabit kabul kuralı notun yazılmasını ve tek kaynak kaydı oluşmasını istiyor. [Deneme kaydı](https://github.com/DorukhanArslan/memory-core/blob/92c8c75b22ad3f0d8d191e438962415b82e95d95/independent-review/december-2026/turn-filter-and-flush.json)

## 64 konu ve 128 koşul

Her satırdaki iki koşul ayrı puanlanır. Aynı örnek birden çok koşulu sınayabilir. Koşul adındaki bağlantı özgün tanımı açar.

### Dosyalar ve çalışma alanları

| Konu | Birinci koşul | İkinci koşul |
|---|---|---|
| Bellek dosyalarını bulma | [Uygun klasör ve dosyaları bulma](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L11) · **Geçti** | [Kısayolları ve özel dosyaları ayırt etme](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L15) · **Geçti** |
| Dosya erişim sınırları | [Farklı biçimde yazılmış yolları denetleme](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L27) · **Ölçülmedi** | [Reddedilen isteğin başka dosyayı değiştirmemesi](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L31) · **Ölçülmedi** |
| Dosyayı tek seferde kaydetme | [Ekleme, değiştirme ve aynı anda yazma](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L43) · **Ölçülmedi** | [Yazma kesilince geriye kalan dosya](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L47) · **Ölçülmedi** |
| Çalışma alanlarını ayırma | [Aynı kurulumda farklı kişileri seçme](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L59) · **Ölçülmedi** | [Dosya ve anıların alanlar arasında karışmaması](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L63) · **Ölçülmedi** |

### Metni sözcüklere ve parçalara ayırma

| Konu | Birinci koşul | İkinci koşul |
|---|---|---|
| Arama sözcüklerini ayırma | [Farklı alfabelerde bulunan sözcükler](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L75) · **Geçti** | [Üretilmiş metinlerde bulunan tüm sözcükler](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L79) · **Geçti** |
| Metinden arama sorgusu oluşturma | [Tırnak ve noktalama içeren sorgular](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L91) · **Geçti** | [Üretilmiş metinlerden çıkan sorgular](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L95) · **Geçti** |
| Kelime eşleşmesine puan verme | [Ham sırayı arama puanına çevirme](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L107) · **Geçti** | [Sınırdaki puan farklarını ayırt etme](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L111) · **Geçti** |
| Markdown notunu parçalara ayırma | [Başlıklar, satırlar ve örtüşen parçalar](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L123) · **Geçti** | [Her parçanın doğru kaynak satırlarını göstermesi](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L127) · **Geçti** |
| Uzun ve çok dilli notları bölme | [Emoji ve Doğu Asya yazılarının uzunluğu](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L139) · **Geçti** | [Parçalar bölünürken geçerli karakterlerin korunması](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L143) · **Geçti** |
| Not parçalarının kaynağı | [Parçanın kimliği ve kaynak kaydı](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L155) · **Geçti** | [Not değişince hangi parçanın yenilendiği](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L159) · **Geçti** |

### Arama dizinini güncel tutma

| Konu | Birinci koşul | İkinci koşul |
|---|---|---|
| Arama dizininin doğru ayara ait olması | [Model, kaynak veya ayar değişikliği](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L171) · **Ölçülmedi** | [Eski ve eksik dizini aramadan önce tanıma](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L175) · **Ölçülmedi** |
| Değişen notları dizine işleme | [Ekleme, taşıma, değiştirme ve silme](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L187) · **Geçti** | [Yeniden açınca değişmemiş notların durumu](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L191) · **Geçti** |
| Yenilenen dizini aramaya açma | [Yenileme sürerken yapılan arama](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L203) · **Geçti** | [Aramanın önceki veya yeni dizini eksiksiz görmesi](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L207) · **Geçti** |
| Önceden hesaplanan metin vektörleri | [Sağlayıcının kaç kez çağrıldığı](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L219) · **Ölçülmedi** | [Değişiklik ve hata sonrası hangi hesapların saklandığı](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L223) · **Ölçülmedi** |
| Arama sırasında dizini güncelleme | [Boş veya güncelliğini yitirmiş dizinde arama](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L235) · **Ölçülmedi** | [Yeniden deneme ve hizmete erişilememe davranışı](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L239) · **Ölçülmedi** |

### Notları bulma ve sıralama

| Konu | Birinci koşul | İkinci koşul |
|---|---|---|
| Anlam benzerliği puanı | [Uyumlu, boş ve farklı boyutlu vektörler](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L251) · **Geçti** | [Eşleşen kaynak ve satırların sırası](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L255) · **Geçti** |
| Kelime ve anlam aramasını birleştirme | [İki aramanın sonuç ve puanlarını birleştirme](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L267) · **Geçti** | [Asgari puan ve yalnız kelimeyle bulunan sonuçlar](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L271) · **Geçti** |
| Dosya adına göre arama | [Tam yol, kısmi yol ve içerik eşleşmesi](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L283) · **Geçti** | [Dosya adı ve içerik aynı anda eşleşince sıralama](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L287) · **Geçti** |
| Birbirini tekrar etmeyen sonuçlar | [Eşit puanlar ve birbirine benzeyen notlar](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L299) · **Geçti** | [Boş veya çok dilli metinde sıra](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L303) · **Geçti** |
| Yeni notlara öncelik | [Tarihe ve geçen süreye göre puan](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L315) · **Geçti** | [Tarihsiz notlar ve sohbetlerin son etkinliği](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L319) · **Geçti** |
| Önemli not ve etkin proje önceliği | [Önem işareti ve etkin proje seçimi](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L331) · **Ölçülmedi** | [Diğer sıralama kurallarıyla birlikte sonuç](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L335) · **Ölçülmedi** |

### Arama ve okuma araçları

| Konu | Birinci koşul | İkinci koşul |
|---|---|---|
| Bellekte arama aracı | [Kabul edilen istekler ve hata yanıtları](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L347) · **Geçti** | [Sonuçların sırası, kaynakları ve uyarıları](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L351) · **Geçti** |
| Notun belirli satırlarını okuma | [İzinli dosya, satır aralığı ve devam işareti](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L363) · **Geçti** | [Dönen metin ve hata ayrıntıları](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L367) · **Geçti** |
| Zaman aşımı ve bekleme süresi | [Yavaş istek ve yeniden deneme zamanı](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L379) · **Ölçülmedi** | [Sonraki isteğin kabulü ve çağrı sayısı](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L383) · **Ölçülmedi** |
| Kaynaklardan biri cevap vermezse | [Farklı arama kaynaklarının ayrı ayrı durması](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L395) · **Ölçülmedi** | [Eksik sonuç, uyarı ve sonraki aramada toparlanma](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L399) · **Ölçülmedi** |

### Sohbetler ve kayıtları

| Konu | Birinci koşul | İkinci koşul |
|---|---|---|
| Hangi sohbetlerin belleğe alınacağı | [Sohbet türü, sahibi ve katılımcıları](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L411) · **Ölçülmedi** | [Aynı bilgilerle dahil edilen ve dışarıda kalanlar](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L415) · **Ölçülmedi** |
| Sohbetten hatırlanacak metni seçme | [Araç çıktıları, hatalı ve yinelenen mesajlar](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L427) · **Fark var** | [Bozuk satırları, arşivleri ve sohbet sıfırlamasını okuma](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L431) · **Geçti** |
| Bir sohbetin başka kaynaktan gelen notları görmesi | [Görünürlük, güven ve unutulan kaynaklar](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L443) · **Ölçülmedi** | [Silme veya sıfırlama sonrası kaynak erişimi](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L447) · **Ölçülmedi** |
| Sohbeti sıfırlarken not alma | [Dosya adı, saat dilimi ve eşzamanlı kayıt](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L459) · **Ölçülmedi** | [Kaynak satırları, ad çakışması ve sonra hatırlama](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L463) · **Ölçülmedi** |
| Sohbete yeniden başladıktan sonra kaldığı yerden devam | [Gerçek sohbet kaydını yeniden açma](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L475) · **Geçti** | [Mesaj sırası ve saklanan bağlam](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L479) · **Geçti** |

### Asistana verilen başlangıç bilgisi

| Konu | Birinci koşul | İkinci koşul |
|---|---|---|
| Açılışta okunacak dosyalar | [Kurulum ve sohbet türüne göre dosya seçimi](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L491) · **Ölçülmedi** | [Seçilen dosyalar ve okuma sırası](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L495) · **Ölçülmedi** |
| Açılış metninin uzunluğu | [Dosya başına ve toplam uzunluk sınırları](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L507) · **Geçti** | [Kısaltılan dosyalar ve tekrarlanan uyarılar](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L511) · **Geçti** |
| Modele bellek bilgisi ve araçları sunma | [Bellek yönergesi, araçlar ve saat bilgisi](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L523) · **Ölçülmedi** | [Metin sırası ve güvenilmeyen içeriğin ayrılması](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L527) · **Ölçülmedi** |
| Sohbet geçmişindeki eksikleri düzeltme | [Eksik, yinelenen veya geçersiz araç çağrıları](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L539) · **Ölçülmedi** | [Asıl kaydı koruyarak modele düzeltilmiş geçmişi verme](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L543) · **Ölçülmedi** |

### Kayıt ve özetleme

| Konu | Birinci koşul | İkinci koşul |
|---|---|---|
| Sohbetten not almayı planlama | [Ayar, model ve günlük notun hedefi](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L555) · **Ölçülmedi** | [Hedef hazırlanamadığında verilen karar](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L559) · **Ölçülmedi** |
| Not alma zamanını seçme | [Kullanım miktarı, dosya boyutu ve sayaçlar](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L571) · **Geçti** | [Otomatik kontrolde atlama ve yeniden deneme](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L575) · **Geçti** |
| Sohbet notunu yazma ve kaydı tamamlama | [Aynı model ve araç adımlarını yürütme](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L587) · **Ölçülmedi** | [Eklenen not, dizin ve işlemin son durumu](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L591) · **Ölçülmedi** |
| Uzayan kalıcı notları kısaltma | [Kullanıcı metni ve boyut sınırı](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L603) · **Geçti** | [Korunan metin, çıkarılan bölüm ve erteleme](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L607) · **Geçti** |
| Uzun sohbeti özetleyip yeniden kurma | [Özetler, kayıt noktaları ve araç çıktıları](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L619) · **Ölçülmedi** | [Yeniden açınca gerekli sonuçların korunması](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L623) · **Ölçülmedi** |
| Modelin metin sınırı aşılırsa | [Sınır aşımı, kısaltma ve yeniden deneme](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L635) · **Ölçülmedi** | [Çağrı sayısı ve korunması gereken mesajlar](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L639) · **Ölçülmedi** |

### Hatırlama ve kalıcı belleğe alma

| Konu | Birinci koşul | İkinci koşul |
|---|---|---|
| Bir notun hatırlandığını kaydetme | [Tekrarlar, gün değişimi ve hatırlama olayları](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L651) · **Geçti** | [Kayda geçen gerçek kaynak ve satır aralığı](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L655) · **Geçti** |
| Kalıcı belleğe alınacak notu seçme | [Puan, güven, yaş ve çeşitliliğe göre sıra](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L667) · **Geçti** | [Puan eşiğinde karar ve seçilen notun görünürlüğü](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L671) · **Geçti** |
| Seçilen notu kalıcı belleğe işleme | [Bellek dosyaları ve kabul kayıtları](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L683) · **Geçti** | [Aday son anda değişirse yeniden kontrol](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L687) · **Geçti** |
| Model yardımıyla notları birleştirme | [Ekleme, birleştirme ve değiştirme kararları](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L699) · **Geçti** | [Kayıp önleme, kaynak geçmişi ve yedek yol](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L703) · **Geçti** |

### Arka planda bellek bakımı

| Konu | Birinci koşul | İkinci koşul |
|---|---|---|
| İlk bellek bakım turu | [Yeni ve yinelenen notları seçme](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L715) · **Geçti** | [Kaynak kontrolü ve tur sonunda yazılanlar](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L719) · **Geçti** |
| REM bakım turu | [Notlardan anlatıyı ve dayanaklarını çıkarma](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L731) · **Ölçülmedi** | [Günlüğe yazma ve hata sonrası durum](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L735) · **Ölçülmedi** |
| Derin bellek bakım turu | [Birleştirilecek notları ve yedek yolu seçme](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L747) · **Ölçülmedi** | [İşlem sırası, kaynaklar ve son bellek kaydı](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L751) · **Ölçülmedi** |
| Bakım günlüğü ve kaynakları | [Kapsam, dayanak, saat ve güven bilgisi](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L763) · **Ölçülmedi** | [Aynı anda yazma veya hata sonrası kayıt](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L767) · **Ölçülmedi** |

### Unutma ve bilgi kaynakları

| Konu | Birinci koşul | İkinci koşul |
|---|---|---|
| Bir bilgiyi ve kaynağını unutma | [Silme önizlemesi ve gerçek silme](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L779) · **Geçti** | [Hangi notların kaldığı ve geri alınan eski sohbetler](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L783) · **Geçti** |
| Unutulan bilginin geri gelmesini önleme | [Silme sürerken arama ve dizin yenileme](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L795) · **Ölçülmedi** | [Eski dizinin silinen bilgiyi yeniden yayımlamaması](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L799) · **Ölçülmedi** |

### Güven ve gizli bilgilerin korunması

| Konu | Birinci koşul | İkinci koşul |
|---|---|---|
| Gizli bilgileri maskeleme | [Şifrenin model, araç ve sohbet kaydında görünürlüğü](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L811) · **Ölçülmedi** | [Uzun metin parçaları ve hata mesajlarında maskeleme](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L815) · **Ölçülmedi** |
| Özel maskeleme kuralları | [Kullanıcının tanımladığı metin desenleri](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L827) · **Ölçülmedi** | [Güven ve kaynak bilgisinin sohbet boyunca korunması](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L831) · **Ölçülmedi** |

### Düzenli kontroller ve zamanlanmış işler

| Konu | Birinci koşul | İkinci koşul |
|---|---|---|
| Düzenli kontrolün çalışma notu | [Notu okuma, yazma, silme ve taşıma](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L843) · **Ölçülmedi** | [Yeniden açınca kalan not ve onarım mesajı](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L847) · **Ölçülmedi** |
| Düzenli kontrolün ne zaman çalışacağı | [Kontrolü atlama ve verilen yanıta göre karar](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L859) · **Ölçülmedi** | [Kontrol mesajının sohbet belleğinin dışında kalması](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L863) · **Ölçülmedi** |
| Zamanlanmış bellek işleri | [Çalışma zamanı, çalışma kaydı ve taşıma](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L875) · **Ölçülmedi** | [İş çalışınca bellekte gözlenen değişiklik](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L879) · **Ölçülmedi** |

### Eşzamanlı işlemler ve hata sonrası toparlanma

| Konu | Birinci koşul | İkinci koşul |
|---|---|---|
| Aynı nota birden çok kişinin yazması | [Eşzamanlı yazma, süre dolması ve kapanma](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L891) · **Ölçülmedi** | [Kilidi devralma ve diğer alanların korunması](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L895) · **Ölçülmedi** |
| Bozuk bellek kaydını bulma ve onarma | [Dizin, kaynak veya kilit kaydındaki bozukluk](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L907) · **Geçti** | [Onarım sonrası sağlam verilerin korunması](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L911) · **Geçti** |
| Yarım kalan bellek işlemi | [Yazma, silme ve dizin güncellemesini kesme](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L923) · **Ölçülmedi** | [Sonraki açılışta kalanlar ve yeniden deneme](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L927) · **Ölçülmedi** |

### Diller ve veri biçimleri

| Konu | Birinci koşul | İkinci koşul |
|---|---|---|
| Sınırdaki sayılarla verilen kararlar | [Sayı dönüştürme ve puan eşiği](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L939) · **Geçti** | [Sınırdaki sayının kayda ve karara etkisi](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L943) · **Geçti** |
| Farklı dillerde sıralama ve metin kesme | [Harfler, emoji ve dosya adlarını karşılaştırma](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L955) · **Geçti** | [Çok dilli örneklerde sıralama ve kısaltma](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L959) · **Geçti** |
| Tarih, saat ve metin desenleri | [Saat farkı, yaz saati ve desen ayarları](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L971) · **Ölçülmedi** | [Desteklenmeyen örneklerin görünür biçimde raporlanması](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L975) · **Ölçülmedi** |

### Kullanıcının baştan sona deneyimi

| Konu | Birinci koşul | İkinci koşul |
|---|---|---|
| Yeni mesaja geçmeden önce bellek kaydı | [Bir bilgiyi kaydedip hemen tekrar sorma](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L987) · **Ölçülmedi** | [Sonraki turdan önce aranabilirlik ve hatanın görünmesi](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L991) · **Ölçülmedi** |
| Yeni sohbette eski bilgiyi hatırlama | [Yeni sohbet ve uygulama yeniden başladıktan sonra arama](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L1003) · **Ölçülmedi** | [Tekrar söylenmeyen bilgiyi kaynağından bulma](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L1007) · **Ölçülmedi** |
| Bir kişinin tercihini güncelleme | [Tercihi değiştirirken ilgisiz bilgileri koruma](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L1019) · **Ölçülmedi** | [Eski ve yeni yanıt, kullanıcı ayrımı ve yazma hatası](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json#L1023) · **Ölçülmedi** |

Dokuz örnekte 39 aşama gözlendi. [Dokuz örneğin kısa kaydı](repair-nine.json)
