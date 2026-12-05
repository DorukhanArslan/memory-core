# Bellek konsolu

Depo kökünden başlatıp tarayıcıda [konsolu aç](http://127.0.0.1:3000).

```bash
python -m pip install ".[demo]"
python -m uvicorn demo.app:app --host 127.0.0.1 --port 3000
```

**İlk konuşma.** Mesaj kutusuna `/hatırla Proje toplantısı perşembe günü.` yaz. Mesajın altındaki `MEMORY.md` ve **Satır farkını gör**, SDK’nın nereye ne yazdığını gösterir. Ardından `/ara toplantı` gönder. Dönen kaynak bağlantısı dosyayı ilgili satırlarda açar. Sohbet ortada, dosyalar solda, seçtiğin turun ayrıntıları sağda kalır.

**Modelle dene.** **Model bağla** ile anahtar girince aynı kutuda doğal dille “Toplantımız perşembe günü, bunu hatırla” yazabilirsin. Araç çağrılarını model seçer. Yanıt akarken SDK’nın hangi aracı çağırdığını görürsün. **Araçlar** menüsü ise aynı konuşmada işlemi kendin seçmeni sağlar. Yerel modda düz metin sözcük araması yapar. `/hatırla`, `/ara`, `/günlük` ve `/tercih` doğrudan ilgili SDK aracını çağırır.

| Konsolda | Deneyebileceğin işlemler |
| --- | --- |
| Dosya gezgini | Alt klasörler dahil Markdown dosyalarını bul, oku, oluştur ve düzenle. Kaynak bağlantısı sağ inceleyiciyi açar. **Bağlam** sekmesi modele verilen dosyaları gösterir. Başka bir düzenleme araya girerse kaydetme işlemi çakışmayı bildirir. |
| Arama ve kaynak | Yerel kelime araması, kaynak satırları, oturum geçmişinde arama, isteğe bağlı embedding ile hibrit arama. |
| Bellek yazımı | Kalıcı not ekleme, düzeltme ve unutma, tarihli günlük, kullanıcı tercihleri. Araçların alanları SDK’nın kendi şemasından üretilir. |
| Oturum ve sohbet | Ana oturum, alt ajan ve zamanlanmış görev için model bağlamını karşılaştır. Mesajları sakla, yeniden aç, oturumu arşivle, günlük aktarımı yap. Bir aracı oturum içinde elle çalıştır veya modele seçtir. LangGraph için konuşma satırlarını ve hassas metin maskelemesini incele. |
| Dizin ve bakım | Dizini denetle veya yenile. Günlükten sinyal topla, hafif, REM ve derin pekiştirme turlarını dene, uygun kayıtları kalıcı belleğe yükselt. Bakım kayıtlarını denetle veya onar. Görev tanımla, kaldır, kontrol listesi yaz ve heartbeat’i elle çalıştır. |
| Konu belleği | Bir konu kimliğine not ekle, ayrı bir konu kimliğiyle ara ve hangi bağlamın modele gittiğini gör. İsteğe bağlı olarak model yanıtının olaylarını akarken izle veya konuşmayı özetlet. |
| Tur izi | Mesajdaki **Turu incele** ile araç girdilerini, çıktıları, kaynakları ve satır farklarını aç. Model turunda gönderilen sistem istemi de görülebilir. Oturum listesinden arşivlenmiş konuşmalara geri dön. |

**Dosyalar.** Kişisel ve iş alanları varsayılan olarak `~/.memory-core/notebook/{personal,work}/` içindedir. `MEMORY_CORE_NOTEBOOK_DIR` ile bu iki klasörü içeren ana dizini seçebilirsin. Önceki defterdeki notlar aynı dosyalardan okunur. Dosya gezgini normal Markdown dosyalarını gösterir. Sembolik bağlantılar ve Git kayıtları kapsam dışıdır. Düzenleyici tek dosyada 4 MiB’a kadar destekler.

Konuşmanın mesajları ve tur izleri seçili çalışma alanındaki yerel SQLite dosyasında saklanır ve sunucu yeniden başladığında açılır. Arama sonucu seçtiğinde dosyanın diskteki güncel hali açılır. **Satır farkı** işlemin yapıldığı anı gösterir. Büyük dosyaların ve uzun sonuçların gösterimi sınırlıdır.

**Model sağlayıcısı.** Anahtarı **Model bağla** ile yalnızca açık tarayıcı sekmesine girebilir veya sunucunun ortamında `OPENAI_API_KEY` tanımlayabilirsin. Sekme anahtarı sayfa yenilenince silinir. Gerekirse `OPENAI_MODEL`, `OPENAI_EMBEDDING_MODEL` ve `OPENAI_BASE_URL` ile modeli ve sağlayıcıyı seç. Yalnızca sohbet, canlı model akışı, model özeti ve hibrit arama çağrıları sağlayıcıya içerik gönderir. Hibrit arama seçili alanın dizinlenebilir bellek belgelerini embedding sağlayıcısına gönderebilir. Normal açılış ve kelime araması yerel çalışır. [SDK çağrıları](../demo/console.py)

## Oracle checkout

Historical integration tests run the real OpenClaw TypeScript through
`scripts/openclaw_oracle_runner.ts`, which supports only the parity pin, release tag
`v2026.9.6` (`eb377ac59e6`, `memory_core/parity/upstream.py`). The default checkout is
`/tmp/openclaw-head`; `OPENCLAW_ORACLE_REPO` points elsewhere. The oracle expects this exact revision.

The tag's `package.json` asks for Node `>=24.16.0 <25 || >=26.1.0` (its SQLite state refuses
Node 25). The runner starts through the checkout's `tsx`, which runs the first `node` on
`PATH`; `OPENCLAW_ORACLE_NODE` names a node binary to use instead (its directory goes first on
`PATH` for the runner, `pnpm` and the run-loop Vitest). tsx, pnpm and Vitest start through
`#!/usr/bin/env node`, so the configured value is resolved to an absolute path (a bare name is
looked up on `PATH`) and must be a binary or symlink named `node`: an alias such as `node24`
is refused with `oracle-node-unsupported`, since the next `node` on `PATH` would run instead of
it. Before each run the oracle client checks the resolved Node against `engines.node` and fails
fast with `oracle-node-unsupported` (or `oracle-node-missing` for a binary that does not run)
instead of failing inside TS.

With `<node-dir>` a directory whose `node` is in that range (for example a version manager's
Node 24 install):

```bash
git clone https://github.com/openclaw/openclaw /tmp/openclaw-head
git -C /tmp/openclaw-head checkout v2026.9.6
(cd /tmp/openclaw-head && PATH=<node-dir>:$PATH \
  npx --yes pnpm@12.4.0 install --ignore-scripts --frozen-lockfile)
export OPENCLAW_ORACLE_REPO=/tmp/openclaw-head
export OPENCLAW_ORACLE_NODE=<node-dir>/node
```

Use a short, fresh `TMPDIR` per run (long paths break tsx's IPC sockets); the runner gives
every operation its own `OPENCLAW_STATE_DIR` and never touches `~/.openclaw`.

One accepted exception to leaving the checkout untouched: the run-loop oracle
(`demo/openclaw_run_loop_oracle.py`) writes
`src/agents/embedded-agent-runner/memory-core-overflow-run-loop.oracle.test.ts` for the length of
one Vitest run and removes it in a `finally` block, because the checkout's Vitest projects only
collect test files inside the repo and the case imports the run-loop harness by relative path.
A killed run can leave the file behind; the next run removes that stale copy and reports it (a
`RuntimeWarning` and `staleTestFileRemoved` in the result), and `git -C <checkout> status`
shows it in between. Run one run-loop oracle per checkout at a time.
