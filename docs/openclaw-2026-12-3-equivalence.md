# OpenClaw v2026.12.3 bellek eşdeğerliği

**59/128 koşul doğrulandı, 69 koşul açık.** Birleşik koşuda 919 örneğin 899 tanesi eşleşti. 1 örnekte davranış farkı görüldü. 19 puansız örnek Aralık sürümünde kaldırılan bir işlevi çağırdığı için ölçülemedi. [128 koşulun Türkçe listesi](https://github.com/DorukhanArslan/memory-core/blob/751d9748afd70afaddd5c2d1d4dbc294f6596832/independent-review/december-2026/durum.md) · [Ölçüm raporu](https://github.com/DorukhanArslan/memory-core/blob/751d9748afd70afaddd5c2d1d4dbc294f6596832/independent-review/december-2026/comparison.json)

Bağımsız Eylül sonucu **125/128**. Aralık karşılaştırması aynı 1.674 girdiyi ve aynı kapsamı kullanıyor. Yukarıdaki puan SDK `f5d02637` ve OpenClaw `v2026.12.3` için ölçüldü. Ek kontrollerin 4 tanesi de geçti. Bu kontroller 1.674 örneğe eklenmiyor. [Doğrulanan sürüm](https://github.com/DorukhanArslan/memory-core/blob/f044534003dc5ceb094988c7807654e3e4ac1026/independent-review/december-2026/release-auth.json)

## Kullanıcı açısından ne değişti?

| Davranış | Aralık sürümünde gözlenen sonuç |
| --- | --- |
| İki sohbetin aynı anda kapanması | İki not da doğru sohbet kaynaklarıyla saklandı. Başka bir uygulama dosya adını önceden almışsa iki sohbet de farklı bir ad buldu. İsim seçildikten sonra hedef dolduğunda, dosyayı yazan OpenClaw bileşeni isteği reddetti. Bu son durum doğrudan dosya bileşeninde ölçüldü. |
| Aynı kelimenin farklı Unicode yazımları | Örneğin bir aksanın harfin içinde veya ayrı bir işaret olarak yazılması aramanın notu bulmasını engellemedi. |
| Çok uzun başlangıç dosyası | Model kısaltma uyarısını her açılışta gördü. Aynı dosya değişmeden yeniden açıldığında uygulama günlüğüne ikinci bir uyarı yazılmadı. |
| Arama sonucunun sırası | Bir not kelimeyle bulunduğunda SDK, varsa o notun gerçek vektör puanını da kullanıyor. Aralık sürümünün sonuç alanları ve sıralaması karşılaştırıldı. |
| Arama listesinin yenilenmesi | Yayın başarılı olduğunda başka bir okuyucu yeni listeyi gördü. Yayın kesildiğinde hangi listenin ve hangi verilerin kaldığı iki tarafta eşleşti. |
| Belirli satırları okumak | Notun istenen satırlarını ve okumaya nereden devam edileceğini gösteren araç 70 örnekte aynı cevabı verdi. |
| Kaydın aranma sıklığı | Bir not farklı günlerde tekrar bulununca kalıcı belleğe aday seçilmesini belirleyen puan ve eşikler doğrulandı. |
| Tam dosya adıyla arama | `memory/kitaplar.md` aranınca yalnızca o dosya geldi. `kitaplar` aranınca sözcüğü içeren ikinci not da bulundu. |
| Bir notu kalıcı belleğe alma | Kaynak metin son anda değişirse iki sistem de yazmayı durdurdu. Daha önce kaydedilmiş bir not ikinci kez eklenmedi. |
| Eski ve yeni notları birleştirme | Yedi örnekte ekleme, birleştirme, eski notun yerini alma ve son anda yapılan düzenlemeyi koruma kararları eşleşti. |
| Arka planda not seçme | Yedi senaryoda iki sistem de aynı notları seçti. On kontrol anında yazılan dosyalar, olaylar ve notların durumu eşleşti. |
| Not değiştiğinde aramayı yenileme | Not ekleme, değiştirme, adlandırma, silme ve yeniden açma örnekleri eşleşti. Eski dizin yenilendiğinde başlık uzun paragrafıyla birlikte bulunabiliyor. |
| Notun hangi bölümünün değiştiğini hatırlama | Bir metnin yalnızca bir bölümü değiştiğinde yeniden yazılan bölümün tarihi güncelleniyor. Aynı kalan bölümün önceki tarihi ve kaynağı korunuyor. |
| Bir sohbetten gelen notları unutma | Üç örnekte önizleme, silme ve tekrar silme sonuçları eşleşti. A sohbeti unutulunca yalnız B’ye ait not korundu. İkinci silmede kaldırılan kayıt sayısı sıfırdı. |
| Sohbeti kapatıp yeniden açma | Eski mesajlar, sıraları ve arama sonuçları iki yeniden açılışta eşleşti. Özel sohbet yalnız ilk işlemde okunabildi. Diskte ve yeniden açılan arama dizininde görünmedi. |
| Unutulan sohbeti yeniden işleme | Önizlemeden sonra A ve B kullanılabiliyordu. A unutulup kayıtlar yeniden açılınca iki bellek işlemi de A’yı dışarıda bıraktı. B her aşamada kullanılabildi. |
| Sohbet geçmişini de arama | Beş sonuç istendiğinde Aralık SDK’sı, OpenClaw gibi en fazla 200 adayı değerlendirmeye alıyor. İki örnekte sonuçlar, sıralama ve puanlar eşleşti. [İki aramanın ölçümü](https://github.com/DorukhanArslan/memory-core/blob/07927fe9a2c4df81696cc5b465dc1d71a45f234a/independent-review/december-2026/session-search-window.json) |
| Sohbet dolduğunda günlük not hazırlama | Eski biçimdeki kullanım sayacı tek başına not hazırlatmadı. Sohbet yeterince büyüyünce iki sistem de hazırlığa başladı. 55 senaryo eşleşti ve iki koşul geçti. Ek kontrolde üç başarısız denemeden sonra ikisi de durdu, sonraki döngüde yeniden denedi. |
| Bozuk bellek kayıtlarını onarma | Arama dizinindeki eski metin ve yanlış kaynak bağlantısı onarıldı. Kaynağı artık olmayan bir kayıt silinirken sağlam kayıtların zamanı korundu. İki sistem de onarım ikinci kez çalıştırılınca aynı sonucu verdi. Dokuz özgün örnek iki koşulu karşıladı. [Dokuz örneğin kısa kaydı](https://github.com/DorukhanArslan/memory-core/blob/751d9748afd70afaddd5c2d1d4dbc294f6596832/independent-review/december-2026/repair-nine.json) |

## Açık kalan işler

**Mevcut 128 koşulun en az 25’i Aralık sürümüyle çelişiyor.** Aynı kurallarla ulaşılabilecek üst sınır 103/128. [Altı yeni bulgu ve önceki 19 koşul](https://github.com/DorukhanArslan/memory-core/blob/884621ca5243ec986dffe2215b83796150080da9/independent-review/december-2026/after-57/sabit-ust-sinir.md) Örneğin eski bir arama dizinini açtık. OpenClaw ve SDK dizini onardı ve istenen notu buldu. Eylül koşulu tam bu örnekte aramayı reddetmeyi ve dizini olduğu gibi bırakmayı zorunlu kılıyor. Başka bir örnekte uygulama yeniden açıldığında doğru not bulundu. OpenClaw dizinin güncellenmeyi beklediğini de bildirdi. Eski koşul bu uyarıya izin vermiyor. [Eski dizin örneği](https://github.com/DorukhanArslan/memory-core/blob/92c8c75b22ad3f0d8d191e438962415b82e95d95/independent-review/december-2026/index-identity-boundary.json) · [Yeniden açma örnekleri](https://github.com/DorukhanArslan/memory-core/blob/92c8c75b22ad3f0d8d191e438962415b82e95d95/independent-review/december-2026/restart-dec3-comparison.json)

- **Sohbet kayıtlarındaki şifreler.** Yapay bir örnekte Aralık sürümü araçtan gelen şifre metnini hem modele hem sohbet kaydına geçirdi. SDK şifreyi maskeliyor. Altı günlükleme biçiminde 468 örnekten 467’si eşleşti. [Gözlemler](https://github.com/DorukhanArslan/memory-core/blob/fb7022abd2fc6559826d10a0d1b6c5ba34c13b46/independent-review/december-2026/redaction.json)
- **Otomatik bakım ve kullanıcı ayrımı.** Paylaşılan kurulumda OpenClaw’ın onarım komutu iki kullanıcıyı da değiştirdi. SDK seçilen kullanıcının kayıtlarını değiştirdi. Depolama ve taşıma sonuçları 39 örneğin 24’ünde aynıydı. [Bakım ölçümü](https://github.com/DorukhanArslan/memory-core/blob/fb7022abd2fc6559826d10a0d1b6c5ba34c13b46/independent-review/december-2026/heartbeat.zip)
- **Kayıt sırasında hata olursa toparlanma.** Korunan yedi sohbet geçmişinin altısı aynı dosyaları, kaynakları ve arama sonuçlarını verdi. Yedinci örnek, yazma hatasını eski bağlantıda tetikliyor. Aralık sürümü bu işlemi başka bir bağlantıda yapıyor. [Yedi geçmişin sonuçları](https://github.com/DorukhanArslan/memory-core/blob/fb7022abd2fc6559826d10a0d1b6c5ba34c13b46/independent-review/december-2026/reset-and-recovery.tar.gz)
- **Eski arşiv ve yeni çalışma alanı.** Sekiz hasarlı sohbet geçmişinde iki sistemin modele gönderdiği mesajlar farklıydı. Yeni bir çalışma alanı açıldığında OpenClaw üç dosyayı yeni şablonlarla oluşturdu. [Sohbet geçmişi](https://github.com/DorukhanArslan/memory-core/blob/f044534003dc5ceb094988c7807654e3e4ac1026/independent-review/december-2026/history-repair.json) · [Şablonlar](https://github.com/DorukhanArslan/memory-core/blob/f044534003dc5ceb094988c7807654e3e4ac1026/independent-review/december-2026/workspace-templates.json)
- **Uzun konuşmalar ve arama dizini.** Modelin tek istekte alabileceği metin aşıldığında gönderilen istek sayısı farklıydı. OpenClaw, arama dizinine yazılan sayısal temsilleri kullanarak bazı geçici kayıtları siliyor. SDK onları saklıyor. [Uzun konuşmalar](https://github.com/DorukhanArslan/memory-core/blob/f044534003dc5ceb094988c7807654e3e4ac1026/independent-review/december-2026/context-overflow.json) · [Arama dizini](https://github.com/DorukhanArslan/memory-core/blob/f044534003dc5ceb094988c7807654e3e4ac1026/independent-review/december-2026/embedding-cache.json)
- **Arama dizininin ayarları.** Ayrı ölçümde 79 örnekten 76 örnek eşleşti. Model adı olmayan üç kayıtta OpenClaw işlemi hatayla durdurdu, SDK sorunu açıklayan bir sonuç verdi. [Dizin ölçümü](https://github.com/DorukhanArslan/memory-core/blob/3d0419b71d43d4ccbfd9903578c43de680a8cc1a/independent-review/december-2026/index-identity-after-upgrade.json)
- **Kalan koşullar.** [Açık iş listesi](https://github.com/DorukhanArslan/memory-core/blob/751d9748afd70afaddd5c2d1d4dbc294f6596832/independent-review/december-2026/acik-kosullar.md) her koşulda neyin görüldüğünü ve hangi kanıtın eksik olduğunu gösterir. Tamamlanma için aynı ürün sürümünde 128/128 ve 1.674/1.674 eşleşme, sıfır engel ve kapsam içinde açık fark kalmaması gerekir. [Tam kapsam](../equivalence/scope.json)

İlk birleşik koşuda 26 puan doğrulandı. Bir sonraki koşuda üç veritabanı açma hatası kaydedildi ve 30 puan doğrulandı. Sürümün kendi depolama ve saat başlatma sırası kullanıldığında bu örnekler tamamlandı. İlk üç hatanın kesin nedeni o koşuda kaydedilemedi. [30 puanlık ilk kayıt](https://github.com/DorukhanArslan/memory-core/blob/f044534003dc5ceb094988c7807654e3e4ac1026/independent-review/december-2026/run-30.json) · [35 puanlık kayıt](https://github.com/DorukhanArslan/memory-core/blob/f044534003dc5ceb094988c7807654e3e4ac1026/independent-review/december-2026/run-35.json)

## Reproduce the December comparison

Use Node **24.22.1**, npm and the frozen Python development environment. This example prepares a disposable directory on Linux. It downloads the pinned release and dependencies once. Subsequent runs can reuse them. The September comparison remains available with `--target v2026.9.9` and its existing setup.

```bash
scratch=$(mktemp -d)
git clone --depth 1 --branch v2026.12.3 https://github.com/openclaw/openclaw.git "$scratch/upstream"
mkdir "$scratch/runtime"
gzip -dc equivalence/targets/december_2026/npm-lock.json.gz > "$scratch/runtime/package-lock.json"
echo '{"private":true,"dependencies":{"openclaw":"2026.12.3"}}' > "$scratch/runtime/package.json"
npm ci --prefix "$scratch/runtime" --cache "$scratch/npm-cache" --ignore-scripts --no-audit --no-fund
npm pack openclaw@2026.12.3 --cache "$scratch/npm-cache" --pack-destination "$scratch" --ignore-scripts
uv run --frozen python scripts/check_equivalence.py --target v2026.12.3 \
  --reference "$scratch/upstream" --node "$(command -v node)" \
  --dependencies "$scratch/npm-cache" --release-runtime "$scratch/runtime/node_modules/openclaw" \
  --release-archive "$scratch/openclaw-2026.12.3.tgz" --report "$scratch/result.json"
```

Exit code 0 means the full gate passed, 1 means a completed measurement has open conditions, and 2 means setup or evidence failed. The JSON summary identifies the measured SDK commit and tree, target, case outcomes, all 128 conditions and the content hash of the companion archive. The archive contains inputs and both complete responses. The release is pinned to source `c690870c055d6fa0c7b421b5e95ed207b2f79704`. [Reference](../equivalence/targets/december_2026/reference.json) · [Release provenance](https://github.com/DorukhanArslan/memory-core/blob/fb7022abd2fc6559826d10a0d1b6c5ba34c13b46/independent-review/december-2026/release-auth.json)
