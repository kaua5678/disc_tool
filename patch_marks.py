from pathlib import Path

p = Path(r"F:\zzz_upgrade\disc_tool\index.html")
t = p.read_text(encoding="utf-8")

subs = [
    (
        '    a.rank = +$("eRank").value; setDirty(true); renderAgents(); };',
        '    a.rank = +$("eRank").value; setDirty(true, { agentId: a.id }); renderAgents(); };',
    ),
    (
        '    a.level = +$("eLevelAgent").value; setDirty(true); };',
        '    a.level = +$("eLevelAgent").value; setDirty(true, { agentId: a.id }); };',
    ),
    (
        '    a.talents = +$("eTalents").value; setDirty(true); };',
        '    a.talents = +$("eTalents").value; setDirty(true, { agentId: a.id }); };',
    ),
    # 武器加入背包后的 dirty
    (
        "    setDirty(true);\n    renderWeaponUi();\n    updateMissingHint();",
        "    setDirty(true, { weapon: true });\n    renderWeaponUi();\n    updateMissingHint();",
    ),
    # 应用 meta 按钮
    (
        "    a.talents = +$(\"eTalents\").value;\n    setDirty(true);\n    renderAgents();",
        "    a.talents = +$(\"eTalents\").value;\n    setDirty(true, { agentId: a.id });\n    renderAgents();",
    ),
    # 删除角色 / 添加角色
    (
        "    G.data.agents = (G.data.agents || []).filter(x => x.id !== a.id);",
        "    G.data.agents = (G.data.agents || []).filter(x => x.id !== a.id);\n    G.data.changedWeapons = true;",
    ),
]
n = 0
for a, b in subs:
    if a in t:
        t = t.replace(a, b, 1)
        n += 1
    else:
        print("MISS:", a[:70].replace("\n", " | "))
p.write_text(t, encoding="utf-8")
print("applied", n, "/", len(subs))
