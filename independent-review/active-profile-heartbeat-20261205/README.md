# OpenClaw v2026.9.9 takip notlarının yeniden okunması

**Araştırma sonucu +0. Sabit puan 125/128.** Bu paket, 5 Aralık 2026’da ayrı bir deneyde çalışan Python okuyucusunu ve o çalışmanın ham kayıtlarını saklıyor. Referans OpenClaw sürümü `bcfc88812a35243893585dbeca87ca41b48272ca`, Python çalışma alanının başlangıç commit’i `73667a1dbba55980e16754444cf3895cc34e85d4`. Ölçümde kullanılan yerel Python değişikliklerinin özgün baytları ayrıca arşivlendi.

| Deneme | Gözlem |
| --- | --- |
| 22 Doctor geçmişi | Her geçmiş iki ayrı OpenClaw profilinde, ikişer aşamada çalıştı. Python her profili o profilin özgün okuyucusuyla aynı noktada okudu. Bulgu, önizleme ve izleyici durumu 338 kapatma sonrası ve 94 canlı okumada eşleşti. Canlı okumaların 48’inde SQLite günlüğü veri içeriyordu. |
| Yedi depo geçmişi | Yeniden açılan iki ayrı depoda yapılan 34 okuma eşleşti. Bir işin sahibi silindiğinde eski notun o işin kimliğiyle okunabilmesi ve açıkça temizlenen bir notun sürüm numarasını koruması buna dahil. |
| Beş normal yapılandırma, önceki okuyucu | OpenClaw varsayılan profil, adlandırılmış profil, kalıtımla gelen ayarlar, JSON5 yorumu ve ek dosyadan gelen ayarları kabul etti. Python giriş noktası beşini de reddetti. Bu ön denemenin ayrı raporu, kullanılan kodun karmasını kendi içine kaydetmiyor. |
| Aynı beş durum, sonraki okuyucu | Sonraki kodla, boş olmayan örnek notlara ait bulgular beş durumda eşleşti. Python ilk üçünde ayarları kendisi buldu. JSON5 ve ek dosya örneklerinde çözümlenmiş ayarları çalışan OpenClaw sağladı. Bu çalışmanın ayrı raporu kendi kaynak karmalarını içeriyor. |

Doctor geçmişlerinde onarımları ve ilk not yazımlarını iki tarafta da gerçek OpenClaw gerçekleştirdi. Python durumu yeniden okuyup tanı koydu. İki profil arasında 24 görev kimliğinin doğru işe bağlı kaldığı ve dokuz rastgele adlı yedek klasöründeki dosyaların içeriklerinin eşleştiği ayrıca denetlendi. Her iki profil de mevcut bir ana veritabanıyla ve kayıtlı izleyici olmadan başladı. Gösterilen kabuk komutunun çalıştırılması bu 22 geçmişte ölçülmedi.

Bir çalışma alanında OpenClaw veritabanı ile bağımsız Python otomasyon deposu birlikte bulunabilir. Tarihçelerde kullanılan Python okuyucusu çalışma alanında varsayılan konumundaki bağımsız depoyu gördüğünde okumayı reddediyordu. Bu paket iki depodan hangisinin seçileceğini ve üretimde aynı sonuçların alınacağını doğrulamıyor. SQLite dosyaları veya kullanıcılara ait notlar içermez.

## Dosyalar

- `doctor-histories.tar.xz` üreticinin özgün 40.648 baytlık paketidir. İçinde 22 örnek, 88 aşamanın ham istek ve çıktıları, süreç gözlemleri, kaynak mühürleri ve deney sürücüleri bulunur.
- `research-receipts-and-source.tar.xz` bağımsız denetim ile kimlik denetiminin çıktıları ve betiklerini, yedi deponun giriş ve okuma kayıtlarını, eski beş ret ile sonraki beş denemenin ayrı raporlarını içerir. `tested-doctor-and-store-source/` dizini eski Doctor ve STORE çalışmaları için mühürlenen Python dosyalarını saklar. `discovery-later/tested-source/` daha sonraki beş gözlemin değişen üç modülünü saklar. Her iki çalışmada da kullanılan aynı taşıma modülü ilk dizindedir.
- [Dört örnekte Python’ın gerçekleştirdiği onarım](PYTHON-REPAIR.md) ayrı bir deneyin kaydını ve başka bir kurulumda tekrar çalıştırma komutunu içerir.
- `provenance-twins.tar.xz` ölçümünde, OpenClaw’ın gerçek SQLite okumalarına `cron.scratch.get` kaynak kodunun yanıt kuralları uygulandığında iki geçmiş de sürüm 1 olarak göründü (canlı Gateway çağrısı ölçülmedi). Doctor önceki aktarımı sürüm 1’de bıraktı, elle girilmiş aynı notu sürüm 2’ye çıkardı ve iki durumda da ortak kaynak dosyasını korudu.

Özgün ölçüm yolları

```text
/workspace/scratch/profile-doctor-demo/provenance-twins/reproduce.py
/workspace/scratch/profile-doctor-demo/provenance-twins/phase.mjs
/workspace/scratch/profile-doctor-demo/provenance-twins/case-9u49nz6c/receipt.json
```

- `SHA256SUMS` arşivleri, açıklamaları, tekrar aracını ve üye listesini doğrular. `members.sha256` ikinci arşivden çıkarılan her dosyanın özgün baytlarını doğrular. Deney betikleri çalıştıkları makinenin gerçek yollarını korur. Sıfırdan tekrar çalıştırmak için sabit OpenClaw dağıtımı, Python bağımlılıkları ve özgün hazırlık adımları gerekir.

```bash
sha256sum --check SHA256SUMS
audit_dir=$PWD
out=$(mktemp -d)
tar -xf research-receipts-and-source.tar.xz -C "$out"
(cd "$out" && sha256sum --check "$audit_dir/members.sha256")
```
