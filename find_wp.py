from pathlib import Path
t = Path(r"F:\zzz_upgrade\disc_tool\index.html").read_text(encoding="utf-8")
s = t.split("<script>",1)[1].rsplit("</script>",1)[0]
i = s.find("eWeaponEquip")
while i != -1:
    seg = s[i-60:i+500]
    if "onclick" in seg:
        print(seg)
        break
    i = s.find("eWeaponEquip", i+1)
