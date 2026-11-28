# Not kaydedildikten sonraki ilk arama

**28 Kasım 2026 · 125/128 (+1).** OpenClaw v2026.9.9 ve SDK’nın OpenClaw uyumluluk modu, günlük nota eklenen bir kelimeyi arama dizininin güncellenme anına göre aynı şekilde gösterdi. `flush.execute-finalize.boundaries` kapandı. Önceki 124 koşulun tamamı korundu. [Genel karşılaştırma](https://github.com/DorukhanArslan/memory-core/actions/runs/46170496898) · [Bağımsız sayım](independent-46170496898.json)

## Aramalarda ne görüldü?

Günlük dosyasında önce yalnızca `obsoletekiwi` yazıyordu. Altına `freshmangosteen` eklendi. Önce eski, hemen ardından yeni kelime arandı. Tabloda “eski not” yalnızca ilk kelimeyi içeren metin, “güncel not” iki kelimeyi de içeren metin anlamına gelir.

| Arama dizini ne zaman güncellendi? | Eski kelimenin araması | Yeni kelimenin araması |
| --- | --- | --- |
| Zamanlamaya müdahale edilmedi (özgün F03) | Eski not | Sonuç yok |
| İki aramadan sonra | Eski not | Sonuç yok |
| İlk arama eski kaydı seçtikten sonra, hâlâ mevcut olduğunu kontrol etmeden önce | Sonuç yok | Güncel not |
| İki arama arasında | Eski not | Güncel not |
| İlk aramadan önce, güncelleme açıkça istendi ve beklendi | Güncel not | Güncel not |

Beş örnekte de güncelleme bittikten sonra aramalar tekrarlandı. Her iki kelimeyle de güncel not bulundu. Dört kontrollü örnekte günlük dosyası ve gerçek arama veritabanı yeniden açılarak metin ve kayıt kimlikleri doğrulandı. Özgün F03 örneğinin iki tam yanıtı eşleşti. Bu örnekte güncellemenin ne zaman biteceği çalıştırmaya göre değişebilir. Önceki 14 yazma ve sonuç kaydı örneği de aynı koşuda geçti.

## Kalanlar

1.674 örneğin **1.671’i eşleşti**, üç eski fark açık kaldı. Bunlar araç cevabının gizlenmesi (F08), gizleme ile kısaltmanın sırası (F09) ve eski tarih biçimi (F15). Bu üç örnekte iki sistemin yanıtları da önceki koşudaki değerlerini korudu. Önceki 1.670 karşılaştırmada durum değiştiren tek örnek F03 oldu. Genel karşılaştırma `mismatched` sonucuyla ve çıkış kodu 1 ile bitti. Engellenen örnek, motor hatası ve değerlendirme hatası sıfırdı.

61 başlık tamamlandı, üç başlık kısmi kaldı. Açık koşullar `sessions.reset-hook.outcomes`, `trust.secret-redaction.outcomes` ve `heartbeat.scratch.boundaries`. Bağımsız sayım 128 koşulun tamamını ve önceki 230 fiziksel doğrulama kaydıyla birlikte toplam 234 kaydı kontrol etti.

## Ölçüm kimlikleri

| Kaynak | Kimlik |
| --- | --- |
| OpenClaw | `v2026.9.9` · `bcfc88812a35243893585dbeca87ca41b48272ca` · Node `v24.16.0` |
| Ürün | `5d828c0dbe2f5e8c82c827a6790aa19073528c94` · 185 SDK dosyasının SHA-256 değeri `764661d39167a28088e5a9cf562a0475aaf10dcbf2695da786aaffe8b22ec292` |
| Ölçüm | `d607da18f5cc5f140a44113558110ab30b1613af` · SDK Git ağacı `c86f10e7863dfdf2949b1144651e26e6f6956604` |
| Kapsam / katalog SHA-256 | 128 koşul `a8e066e63970dd0be734485d62a5932640894b8c0a42f47ac3eb67f784cbc7b9` · 1.674 örnek `785eafa7199e5b9c323f63c610b14f9c28694f5f4b1980a57bd7dbc578baa57b` |
| Tam rapor | 1.932.759.720 bayt · `929c3b6316edf0c26089a3fbc4954b45614b2465148c477f30f8d1a3be2eb217` |
| Bu koşunun özet ZIP’i | GitHub `15279322791` · 390.637 bayt · `72ce6390a55ca7277513eae070a94e44024a7b2284663bc1e4da829473ef4455` |
| Önceki özet ZIP’i | GitHub `15222490229` · 381.755 bayt · `73339d91421c91cf78c82775560b16f2fd7dce8bb77ad7cb5117e3b39dc16e85` |
| Sonuç açıklanmadan önce kaydedilen sayım betiği | `50fd1793ccae4467aa59db254cd967fa25d13d13` · SHA-256 `645e1ce6a4d246511f5185aaee8e87c5ff90ac9f6216ccbf212517752836198e` |

## Sayımı yeniden üretmek

Git, Python 3.12 ve `uv` bulunan bir ortamda bu denetim dalının depo kökünden çalıştırın. Normal bir klonda uzak denetim dallarının Git geçmişi de bulunur. Betik iki özet arşivini, GitHub’ın verdiği kimlikleri ve ölçümde kullanılan kaynakları okur. Ardından 124 puanlık önceki kayıtla karşılaştırır. [Sayım betiği](review_first_recall.py) · [124 koşulun bağımsız kaydı](https://github.com/DorukhanArslan/memory-core/tree/c78885231cf01a498bfeaa0fc6c4d0508d070c15/independent-review/read-only-flush)

```bash
audit_dir="$PWD/independent-review/first-recall"
review_dir=$(mktemp -d)
measurement="$review_dir/measurement"
git worktree add --detach "$measurement" d607da18f5cc5f140a44113558110ab30b1613af
for run in 46020719989 46170496898; do
  cp "$audit_dir/full-$run.zip" "$audit_dir/full-$run-envelope.json" "$review_dir/"
  python -m zipfile -e "$review_dir/full-$run.zip" "$review_dir/full-$run"
done
uv sync --frozen --no-dev --no-install-project --project "$measurement" --python 3.12
"$measurement/.venv/bin/python" "$audit_dir/review_first_recall.py" \
  --measurement "$measurement" --summary "$review_dir/full-46170496898" \
  --previous-summary "$review_dir/full-46020719989" --run 46170496898 \
  --head d607da18f5cc5f140a44113558110ab30b1613af \
  --product 5d828c0dbe2f5e8c82c827a6790aa19073528c94 \
  --archive-sha256 72ce6390a55ca7277513eae070a94e44024a7b2284663bc1e4da829473ef4455 \
  > "$review_dir/recount.json"
cmp "$review_dir/recount.json" "$audit_dir/independent-46170496898.json"
sha256sum "$review_dir/recount.json"
```

Yeniden üretilen kararın SHA-256 değeri `768a519c03dab27c71e94440fefc23762ec14cbc78c4c58f24926327bf29a0fe`.

## Main doğrulaması

PR #37, `3054d160ecd90c915e26c537908e1f5f11e75d56` olarak main’e birleşti. Uzak main’den alınan bu sürüm ile ölçülen `d607da18` sürümünün SDK dosyaları aynı Git ağacına sahip (`c86f10e7863dfdf2949b1144651e26e6f6956604`). PR’ın son sürümü `0c9aa81` ile birleşen sürümün tüm dosyaları da birebir eşleşti. [Birleşen PR](https://github.com/DorukhanArslan/memory-core/pull/37) · [Main’deki takip listesi](https://github.com/DorukhanArslan/memory-core/blob/3054d160ecd90c915e26c537908e1f5f11e75d56/docs/parity-completion-checklist.md)
