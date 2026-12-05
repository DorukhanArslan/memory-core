# 57 puandan sonra incelenen açık koşullar

Birleşik ölçüm **57/128**. Aşağıdaki incelemeler, sıradaki puan için hangi işin gerektiğini gösteriyor. [Birleşik sonuç](../comparison.json) · [128 koşul](../durum.md) · [Güncel üst sınır 103/128](sabit-ust-sinir.md)

| Kullanıcı ne görüyor? | Neden açık? | Kayıt |
|---|---|---|
| Alice kendi notlarını, Bob kendi notlarını buldu. Bir not değiştiğinde, silindiğinde veya sohbet yeniden açıldığında bu ayrım korundu. | Üç özgün akışta 27 arama yapıldı. OpenClaw beşinde dizinin henüz güncel olmadığı uyarısını verdi. SDK aynı notları uyarısız gösterdi. Arka plandaki dosya izleyicisinin zamanlaması, Alice’in uyarısını değiştirebildi. | [27 arama ve tekrar komutu](workspace-isolation.json) · [İki ürünün ham kayıtları](workspace-pairs.tar.xz) |
| İki sohbet aynı anda kapandığında Aralık sürümü iki notu ve kaynaklarını korudu. | Yazılamayan klasörde iki ürün de not yayımlamadı. OpenClaw klasör kilidini alırken durdu. Özgün kural daha sonra gerçekleşecek bir kaynak kaydının yazılıp geri alınmasını da istiyor. | [Hata denetimleri](reset-hook.json) · [Kapanan sohbetler](../concurrent-notes.tar.gz) |
| Eski sayaçlı kısa bir sohbet, sıraya alınmış iki günlük yazısını başlatmadı. | Özgün yazma koşulu bu örnekte en az bir gerçek model çağrısı istiyor. Aralık sürümü 336 baytlık sohbette modele hiç gitmedi. | [Sohbet, özgün kural ve ölçüm](flush-execution.json) |
| İlk kullanıcı yazma sırasını aldığında uygulama yazma bölümüne girdi. | Uygulama sırayı süreç içinde tuttu. Eski kural o anda diskte sahiplik kaydı istiyor. | [İlk yazıcı beklerken diskten okunan durum](workspace-lock.json) |
| Sekiz birleşik aramada ve on iki sıralama örneğinde son listeler eşleşti. | Eski kural önem ve proje etkileri için iki ayrı ara liste de istiyor. Aralık sürümü iki etkiyi tek adımda uyguluyor. | [Karşılaştırılan sonuçlar](ranking.json) |
| Bir sohbet unutulduğunda arama dizininin nasıl yenilendiğini inceledik. | Eski koşul, zamanlayıcı ile dizin yenileme işlemini aynı iş parçacığında izlemeyi gerektiriyor. Aralık sürümü dosya değişimini ayrı bir işçide görüyor ve dizin yöneticisine ileti gönderiyor. On üç akışın tamamında unutulan notun davranışı henüz ölçülmedi. | [Özgün koşul ve Aralık sürümünün kaynakları](forget-index.json) |
