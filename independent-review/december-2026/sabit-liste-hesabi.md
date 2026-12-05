# Aralık sürümünde sabit listeyle ulaşılabilecek puan

**59/128 koşul doğrulandı. Sabit kurallar ve 1.674 kayıtlı örnek korunursa ulaşılabilecek puan en fazla 94/128.** Açık 69 koşulun 31’inde Aralık sürümü zorunlu bir kuralla çelişiyor. Üç ayrı koşula hiç örnek atanmamış. Kalan 35 koşulun kaçının geçebileceği henüz bilinmiyor. [Birleşik ölçüm](comparison.json) · [Koşul kimlikleri ve hesap](sabit-liste-hesabi.json)

## Eski kuralla çelişen 31 koşul

Önceki incelemelerde 25 farklı koşul belgelendi. Aşağıdaki altı koşulda da yayımlanmış ölçüler özgün kuralla karşılaştırıldı. [Önceki 25 koşul](after-57/sabit-ust-sinir.md)

| Kullanıcının gördüğü davranış | Koşul | Aralık sürümünde gözlenen fark |
|---|---:|---|
| Yeni bir çalışma klasörü açma | 2 | Eski kural beş başlangıç dosyasının paket içeriğini birebir eşleştiriyor. Aralık paketinde üçünün metni değişmiş. [Beş dosyanın ölçümü](workspace-templates.json) · [Kural](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/bootstrap-discovery-runtime.mjs#L84-L90) |
| Modele sığmayacak kadar uzun bir mesaj gönderme | 2 | İki koşulun ortak örneği bir model çağrısı istiyor. Aralık sürümü, mesaj bağlama sığmadığı için çağrıdan önce durdu. [Çağrı kaydı](context-overflow.json) · [Kural](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/provider_overflow_native.py#L177-L180) |
| Olağan bir sohbetten otomatik not çıkarma | 1 | Kural, sohbetin orta adımında iki model çağrısı ve bir not istiyor. Aralık sürümü eski sayacı geçerli kabul etmedi. Adımda modele gitmedi, dosya yazmadı. [Orta adımın kaydı](turn-filter-and-flush.json) · [Kural](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/heartbeat_turn_boundaries.py#L143-L155) |
| İlk not yazma denemesinden sonra toparlanma | 1 | Sınır koşulu ilk denemenin hata sayacını bire çıkardığı Eylül kaydını zorunlu tutuyor. Aralık sürümünde ilk deneme atlandı. [İlk deneme ve Eylül kaydı](acik-kosullar.json) · [Kural](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/flush_first_recall.py#L211-L224) |

## Kayıtlı örneği olmayan üç koşul

Eylül’de 125/128 veren özgün listenin tamamı yeniden sayıldı. Sohbet kapanışının sonucu, gizli bilgilerin maskelenmesinin sonucu ve periyodik bakım deposunun sınır davranışı için puan verecek örnek atanmamış. Örneğin Aralık sürümü aynı anda kapanan iki sohbetin iki notunu da koruyor. Mevcut puanlama bir koşulu kapatmak için o koşula atanmış örnek istiyor. Bu üç koşul yukarıdaki 31’den ayrı. [Eylül ölçümü](https://github.com/DorukhanArslan/memory-core/actions/runs/46170496898) · [Özgün puanlama](https://github.com/DorukhanArslan/memory-core/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/harness.py#L3317-L3320) · [İki notun kaydı](concurrent-notes.tar.gz)
