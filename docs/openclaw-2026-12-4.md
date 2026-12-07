# OpenClaw v2026.12.4 ile bellek karşılaştırması

Etiket `v2026.12.4`, kaynak commit’i `ba32dcf00fb71074f3e8bac94d14c1cb009430a0`. Ölçüm Node 24.22.1, yayımlanmış npm paketi, etiketin TypeScript kodu ve Python SDK’sını kullanır. [Referans ve npm bütünlük değeri](../equivalence/reference.json) · [Ortak oturum girdileri](../equivalence/targets/current/sessions.json)

## 7 Aralık 2026 ölçümü

SDK commit’i `fc01f8868d4ec6d493cde1241c8989f30c36444f`. Her uygulama aynı girdileri kendi SQLite deposuna yazdı. Yazan süreç kapandıktan sonra ikinci bir süreç oturumu açtı. Sekiz gözlemin yedisi eşleşti. [İki tarafın ham çıktıları](evidence/openclaw-2026-12-4.json)

| Davranış | Sonuç | Gözlem |
| --- | --- | --- |
| Dallanmış oturumu yeniden açma | Eşleşti | Yan daldaki not diskte kaldı. Yalnızca seçili daldaki toplantı notu bağlama girdi. |
| Örtüşen iki geçmiş okuması | Eşleşti | Okuyuculardan biri kapandıktan sonra diğeri aynı dört kayıt kimliğini aynı sırada okudu. |
| Yeni tur başlamadan geçmişi okuma | 2/2 eşleşti | Hem restart hem normal takip örneğinde önceki istek ve alt ajanın sonucu yeniden açılışta görünüyordu. |
| Normal takip mesajıyla tura girme | Eşleşti | İki uygulama da önceki isteği korudu ve alt ajan yanıtını görünür daldan çıkardı. |
| Sistem kaynaklı restart mesajıyla tura girme | **Fark var** | OpenClaw önceki isteğin yanında “The helper confirmed Monday.” yanıtını da korudu. SDK’nın görünür dalında yalnızca önceki istek kaldı. |
| Kaydedilmiş sıkıştırma özetini okuma | Eşleşti | Özet, korunacak ilk mesaj ve ardından gelen mesaj aynı bağlama geri yüklendi. |
| Yeni sıkıştırma özeti yazma ve okuma | Eşleşti | Yeni özetin üst kaydı, zamanı, korunan mesajı, sıkıştırma öncesi token sayısı ve yeniden okunan bağlam aynıydı. Her iki tarafta otomatik üretilen kayıt kimliği yazılan kayıtla doğrulandı. |

Restart ve normal takip aynı metni, aynı önceki mesajları ve aynı alt ajan sonucunu kullanır. Tek değişken yeni mesajın `internal_system/restart` kökenidir. Fark, yeni tur açılırken görünür geçmiş seçildiğinde ortaya çıkar.

Ayrıca sabitlenmiş OpenClaw kaynağındaki dört test geçti. Bunlar paylaşımlı geçmiş aramasında ikinci okuyucunun kapanmasını, iki ayrı geçmişte restart davranışını ve sıkıştırma sırasında reddedilen bir aracın tanımının korunup yeniden oynatma yetkisinin verilmemesini kapsar. Son davranış için SDK tarafında eşlenmiş bir ölçüm hâlâ açık. Buradaki sıkıştırma karşılaştırması önceden verilmiş bir özetin saklanmasını ve bağlama alınmasını ölçer. Modelin özet üretimi ve tüm bellek davranışlarının doğrulanması ayrı çalışmadır. [Geçmiş araması](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/config/sessions/session-transcript-search.worker.test.ts) · [Restart](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/agents/embedded-agent-runner/run/attempt-session-boundary.orphan.test.ts) · [Sıkıştırma](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/agents/embedded-agent-runner/compact.hooks.test.ts)

## Tekrar çalıştırma

GitHub Actions’ta **Current OpenClaw memory comparison** iş akışını seçip **Run workflow** ile çalıştırın. İş akışı kaynak etiketini indirir, etiketin pnpm kilidini ve yayımlanmış paket için kaydedilmiş npm kilidini kurar. Aynı adımlar yerelde de çalışır. [Kurulum ve komut](../.github/workflows/equivalence-december.yml)

`scripts/check_equivalence.py` varsayılan olarak bu etiketi seçer. `--smoke` yalnızca tablodaki sekiz gözlemi değerlendirir. Tümü eşleşirse çıkış kodu 0, fark varsa 1 olur. Tam kapsam henüz açık olduğu için varsayılan tam karşılaştırma 1 döner. Kurulum veya ölçüm hatası 2 döner. JSON raporu her iki tarafın çıktılarını, SDK commit’ini ve ölçülen kaynak ağacını içerir. Eylül ve 3 Aralık karşılaştırmaları açık sürüm seçimiyle tekrar çalıştırılabilir.


OpenClaw’ın dört kendi testini çalıştırmak için sabitlenmiş kaynak deposunda bağımlılıkları kurduktan sonra şu komutu kullanın.

```sh
CI=true pnpm exec vitest run --maxWorkers=1 \
  -t 'keeps a shared-host search open while its sibling endpoint retires|keeps refused compaction definitions without granting replay access|keeps accepted input in context through restart' \
  src/config/sessions/session-transcript-search.worker.test.ts \
  src/agents/embedded-agent-runner/compact.hooks.test.ts \
  src/agents/embedded-agent-runner/run/attempt-session-boundary.orphan.test.ts
```
