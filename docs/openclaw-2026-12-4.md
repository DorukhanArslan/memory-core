# OpenClaw v2026.12.4 ile bellek karşılaştırması

Etiket `v2026.12.4`, kaynak commit’i `ba32dcf00fb71074f3e8bac94d14c1cb009430a0`. Ölçüm Node 24.22.1, yayımlanmış npm paketi, etiketin TypeScript kodu ve Python SDK’sını kullanır. [Referans ve npm bütünlük değeri](../equivalence/reference.json) · [Ortak oturum girdileri](../equivalence/targets/current/sessions.json)

## Tekrar çalıştırma

GitHub Actions’ta **Current OpenClaw memory comparison** iş akışını seçip **Run workflow** ile çalıştırın. İş akışı kaynak etiketini indirir, etiketin pnpm kilidini ve yayımlanmış paket için kaydedilmiş npm kilidini kurar. Aynı adımlar yerelde de çalışır. [Kurulum ve komut](../.github/workflows/equivalence-december.yml)

`scripts/check_equivalence.py` varsayılan olarak bu etiketi seçer. `--smoke` yalnızca aşağıdaki gözlemleri değerlendirir. Tümü eşleşirse çıkış kodu 0, fark varsa 1 olur. Tam kapsam henüz açık olduğu için varsayılan tam karşılaştırma 1 döner. Kurulum veya ölçüm hatası 2 döner. JSON raporu her iki tarafın çıktılarını, SDK commit’ini ve ölçülen kaynak ağacını içerir. Eylül ve 3 Aralık karşılaştırmaları açık sürüm seçimiyle tekrar çalıştırılabilir.
