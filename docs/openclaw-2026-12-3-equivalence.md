# OpenClaw v2026.12.3 bellek eşdeğerliği

**26/128 koşul doğrulandı.** Birleşik ölçümde 427 örneğin tamamı eşleşti. Diğer 102 koşul bu koşuda doğrulanmadı. Eylül sürümünün ayrı sonucu 125/128. Kaynak sürümü değişince aynı örneklerin yeniden çalıştırılması gerekiyor. [128 koşulun sonucu](https://github.com/DorukhanArslan/memory-core/blob/fb7022abd2fc6559826d10a0d1b6c5ba34c13b46/independent-review/december-2026/run-26.json)

## Kullanıcı açısından ne değişti?

| Davranış | Aralık sürümünde gözlenen sonuç |
| --- | --- |
| İki sohbetin aynı anda kapanması | İki not da doğru sohbet kaynaklarıyla saklandı. Başka bir uygulama dosya adını önceden almışsa iki sohbet de farklı bir ad buldu. İsim seçildikten sonra hedef dolduğunda, dosyayı yazan OpenClaw bileşeni isteği reddetti. Bu son durum doğrudan dosya bileşeninde ölçüldü. |
| Aynı kelimenin farklı Unicode yazımları | Örneğin bir aksanın harfin içinde veya ayrı bir işaret olarak yazılması aramanın notu bulmasını engellemedi. |
| Çok uzun başlangıç dosyası | Model kısaltma uyarısını her açılışta gördü. Aynı dosya değişmeden yeniden açıldığında uygulama günlüğüne ikinci bir uyarı yazılmadı. |
| Arama sonucunun sırası | Bir not kelimeyle bulunduğunda SDK, varsa o notun gerçek vektör puanını da kullanıyor. Aralık sürümünün sonuç alanları ve sıralaması karşılaştırıldı. |
| Arama listesinin yenilenmesi | Yayın başarılı olduğunda başka bir okuyucu yeni listeyi gördü. Yayın kesildiğinde hangi listenin ve hangi verilerin kaldığı iki tarafta eşleşti. |

## Açık kalan işler

- **Sohbet kayıtlarındaki şifreler.** Yapay bir örnekte Aralık sürümü araçtan gelen şifre metnini hem modele hem sohbet kaydına geçirdi. SDK şifreyi maskeliyor. Altı günlükleme biçiminde 468 örnekten 467’si eşleşti. [Gözlemler](https://github.com/DorukhanArslan/memory-core/blob/fb7022abd2fc6559826d10a0d1b6c5ba34c13b46/independent-review/december-2026/redaction.json)
- **Otomatik bakım ve kullanıcı ayrımı.** Paylaşılan kurulumda OpenClaw’ın onarım komutu iki kullanıcıyı da değiştirdi. SDK seçilen kullanıcının kayıtlarını değiştirdi. Depolama ve taşıma sonuçları 39 örneğin 24’ünde aynıydı. [Bakım ölçümü](https://github.com/DorukhanArslan/memory-core/blob/fb7022abd2fc6559826d10a0d1b6c5ba34c13b46/independent-review/december-2026/heartbeat.zip)
- **Kayıt sırasında hata olursa toparlanma.** Korunan yedi sohbet geçmişinin altısı aynı dosyaları, kaynakları ve arama sonuçlarını verdi. Yedinci örnek, yazma hatasını eski bağlantıda tetikliyor. Aralık sürümü bu işlemi başka bir bağlantıda yapıyor. [Yedi geçmişin sonuçları](https://github.com/DorukhanArslan/memory-core/blob/fb7022abd2fc6559826d10a0d1b6c5ba34c13b46/independent-review/december-2026/reset-and-recovery.tar.gz)
- **Kalan koşullar.** Aşağıdaki karşılaştırma her koşulu ayrı satırda gösterir. Tamamlanma için aynı ürün sürümünde 128/128 ve 1.674/1.674 eşleşme, sıfır engel ve kapsam içinde açık fark kalmaması gerekir. [Tam kapsam](../equivalence/scope.json)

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
