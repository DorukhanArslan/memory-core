### Sabit listeyle ilgili beş ek koşul

Dört kayıtlı örnek, önceki rapordaki 14 koşula ek olarak **5 ayrı koşulun** Aralık sürümünde neden geçemediğini gösteriyor. Böylece aynı sürüm ve aynı kabul kuralları için gösterilebilen üst sınır **109/128**. Bu inceleme doğrulanmış puana 0 ekledi. [Önceki 14 koşul](https://github.com/DorukhanArslan/memory-core/blob/e58dd53/independent-review/december-2026/durum.md) · [Koşul kimlikleri ve ölçümler](frozen-criteria-index.json)

| Örnek | Koşul | Ne görüldü? |
|---|---:|---|
| Eski arama dizinini açma | 1 | Sabit örnek, biçim 6 ile karşılaşan aramanın elle onarımı beklemesini istiyor. Aralık sürümü biçim 7 kullanıyor. İlk arama notu buldu ve diskte biçimi 7 yaptı. Python SDK da aynı notu buldu. |
| Zamanlanmış bellek bakımı | 2 | İki koşul, yanıttan önce çalışan iki ayrı bakım işlevinin kayıtlı olmasını istiyor. Aralık sürümü bir tane kaydetti. Dört çağrının birinde davranış da değişti. Düzenli kontrol geldiğinde Aralık sürümü bakımın ayarlanan sınır nedeniyle kapalı olduğunu bildirdi, SDK bu çağrıya yanıt vermedi. |
| Yerel araç çağrısının kaydı | 1 | Araç, örnekteki yerel bilgiyi eksiksiz döndürdü. Eski koşul, çağrı girdisinin ve sonucunun doğrulama özetlerini de istiyor. Aralık sürümü bu olayda yalnız araç adını bildirdi ve ayrı bitiş kaydına sohbet turunun kimliğini ekledi. İnceleme tek yerel okumayı kapsıyor. |
| Yeni yazılan notu sonraki mesajda hatırlama | 1 | OpenClaw çay tercihini kaydetti ve ilk aramada doğru satırı buldu. Arama yanıtının adı ve alanları değiştiği için eski örnek notu açma adımına geçemedi. Bu denemede kullanıcı hata yanıtı aldı. |

[İlk üç örneğin ölçümleri](frozen-criteria-witnesses.json) · [İlk üç örneğin kayıtları](frozen-criteria-records.zip) · [Çay tercihi örneği](host-turn-barrier-cold-ascii.json)
