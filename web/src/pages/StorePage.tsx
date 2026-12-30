import { useCallback, useEffect, useLayoutEffect, useState } from "react";
import { Boxes, Package, Plug, Puzzle, Search } from "lucide-react";
import { Badge } from "@nous-research/ui/ui/components/badge";
import { Button } from "@nous-research/ui/ui/components/button";
import { Input } from "@nous-research/ui/ui/components/input";
import { Spinner } from "@nous-research/ui/ui/components/spinner";
import { H2 } from "@nous-research/ui/ui/components/typography/h2";
import { Card, CardContent } from "@nous-research/ui/ui/components/card";
import { api } from "@/lib/api";
import type {
  SkillHubResult,
  StoreCatalogResponse,
} from "@/lib/api";
import { usePageHeader } from "@/contexts/usePageHeader";
import { useToast } from "@nous-research/ui/hooks/use-toast";
import { Toast } from "@nous-research/ui/ui/components/toast";
import { cn } from "@/lib/utils";

type Tab = "bundles" | "skills" | "plugins" | "mcp";

const TABS: Array<{ id: Tab; label: string; icon: typeof Boxes }> = [
  { id: "bundles", label: "Bundles", icon: Boxes },
  { id: "skills", label: "Skills", icon: Package },
  { id: "plugins", label: "Plugins", icon: Puzzle },
  { id: "mcp", label: "MCP", icon: Plug },
];

export default function StorePage() {
  const { setEnd } = usePageHeader();
  const [tab, setTab] = useState<Tab>("bundles");
  const [catalog, setCatalog] = useState<StoreCatalogResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const { toast, showToast } = useToast();
  const [query, setQuery] = useState("");
  const [skillResults, setSkillResults] = useState<SkillHubResult[]>([]);
  const [searchingSkills, setSearchingSkills] = useState(false);
  const [skillSources, setSkillSources] = useState<Array<{ id: string; label: string }>>([]);

  const loadCatalog = useCallback(async () => {
    setLoading(true);
    try {
      setCatalog(await api.getStoreCatalog());
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Failed to load store", "error");
    } finally {
      setLoading(false);
    }
  }, [showToast]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- async load / derived reset; no synchronous setState in effect
    void loadCatalog();
  }, [loadCatalog]);

  useEffect(() => {
    void api
      .getSkillHubSources()
      .then((res) => setSkillSources(res.sources || []))
      .catch(() => {});
  }, []);

  useLayoutEffect(() => {
    setEnd(
      <div className="flex items-center gap-2">
        <Badge tone="secondary">Store</Badge>
      </div>,
    );
  }, [setEnd]);

  const toggleBundle = async (preset: string, applied: boolean) => {
    setBusy(preset);
    try {
      if (applied) {
        await api.revertStoreBundle(preset);
        showToast(`Reverted bundle ${preset}`, "success");
      } else {
        await api.applyStoreBundle(preset);
        showToast(`Applied bundle ${preset}`, "success");
      }
      await loadCatalog();
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Bundle action failed", "error");
    } finally {
      setBusy(null);
    }
  };

  const searchSkills = async () => {
    if (!query.trim()) return;
    setSearchingSkills(true);
    try {
      const res = await api.searchSkillsHub(query.trim());
      setSkillResults(res.results || []);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Skills search failed", "error");
    } finally {
      setSearchingSkills(false);
    }
  };

  const installSkill = async (identifier: string) => {
    setBusy(identifier);
    try {
      await api.installSkillFromHub(identifier);
      showToast("Skill installed", "success");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Install failed", "error");
    } finally {
      setBusy(null);
    }
  };

  const togglePlugin = async (name: string, enabled: boolean) => {
    setBusy(name);
    try {
      if (enabled) {
        await api.disableAgentPlugin(name);
      } else {
        await api.enableAgentPlugin(name);
      }
      await loadCatalog();
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Plugin action failed", "error");
    } finally {
      setBusy(null);
    }
  };

  const installMcp = async (name: string) => {
    setBusy(name);
    try {
      await api.installMcpCatalogEntry(name);
      showToast(`Installing ${name} — restart your session to use it`, "success");
      await loadCatalog();
    } catch (err) {
      showToast(err instanceof Error ? err.message : "MCP install failed", "error");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="mx-auto w-full max-w-6xl space-y-6 p-4 md:p-6">
      <div>
        <H2>Store</H2>
        <p className="mt-1 text-sm opacity-70">
          Install capability bundles, skills, plugins and MCP servers.
        </p>
      </div>

      <div className="flex flex-wrap gap-2 border-b border-border pb-2">
        {TABS.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            type="button"
            onClick={() => setTab(id)}
            className={cn(
              "flex items-center gap-2 rounded-md px-3 py-1.5 text-sm transition-colors",
              tab === id
                ? "bg-primary/15 text-primary"
                : "opacity-70 hover:bg-muted hover:opacity-100",
            )}
          >
            <Icon className="h-4 w-4" />
            {label}
          </button>
        ))}
      </div>

      {loading ? (
        <div className="flex items-center gap-2 py-10">
          <Spinner /> Loading…
        </div>
      ) : (
        <>
          {tab === "bundles" && (
            <div className="grid gap-3 sm:grid-cols-2">
              {(catalog?.bundles || []).map((bundle) => (
                <Card key={bundle.id}>
                  <CardContent className="space-y-3 p-4">
                    <div className="flex items-start justify-between gap-3">
                      <div>
                        <div className="font-semibold">{bundle.label}</div>
                        <p className="mt-1 text-sm opacity-70">{bundle.description}</p>
                      </div>
                      {bundle.applied && <Badge tone="success">applied</Badge>}
                    </div>
                    <div className="flex flex-wrap gap-1 text-xs opacity-70">
                      {bundle.skills.length > 0 && <span>{bundle.skills.length} skills</span>}
                      {bundle.toolsets.length > 0 && <span>· {bundle.toolsets.length} toolsets</span>}
                      {bundle.plugins.length > 0 && <span>· {bundle.plugins.length} plugins</span>}
                      {bundle.mcps.length > 0 && <span>· {bundle.mcps.length} MCPs</span>}
                    </div>
                    <Button
                      ghost={bundle.applied}
                      size="sm"
                      disabled={busy === bundle.id}
                      onClick={() => void toggleBundle(bundle.id, bundle.applied)}
                    >
                      {busy === bundle.id
                        ? "Working…"
                        : bundle.applied
                          ? "Revert"
                          : "Apply bundle"}
                    </Button>
                  </CardContent>
                </Card>
              ))}
            </div>
          )}

          {tab === "skills" && (
            <div className="space-y-4">
              <div className="flex gap-2">
                <Input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") void searchSkills();
                  }}
                  placeholder="Search skills across the hub…"
                />
                <Button onClick={() => void searchSkills()} disabled={searchingSkills}>
                  <Search className="mr-2 h-4 w-4" />
                  {searchingSkills ? "Searching…" : "Search"}
                </Button>
              </div>
              {skillSources.length > 0 && (
                <p className="text-xs opacity-60">
                  Sources: {skillSources.map((s) => s.label).join(", ")}
                </p>
              )}
              {skillResults.length === 0 ? (
                <p className="text-sm opacity-70">
                  Search the skill hub to find installable skills from trusted
                  sources. Installed skills appear under Skills.
                </p>
              ) : (
                <div className="space-y-2">
                  {skillResults.map((skill) => (
                    <Card key={skill.identifier}>
                      <CardContent className="flex items-start justify-between gap-3 p-4">
                        <div>
                          <div className="flex items-center gap-2 font-semibold">
                            {skill.name}
                            <Badge tone="secondary">{skill.trust_level || skill.source}</Badge>
                          </div>
                          <p className="mt-1 text-sm opacity-70">{skill.description}</p>
                        </div>
                        <Button
                          size="sm"
                          disabled={busy === skill.identifier}
                          onClick={() => void installSkill(skill.identifier)}
                        >
                          {busy === skill.identifier ? "Installing…" : "Install"}
                        </Button>
                      </CardContent>
                    </Card>
                  ))}
                </div>
              )}
            </div>
          )}

          {tab === "plugins" && (
            <div className="space-y-2">
              {(catalog?.plugins || []).map((plugin) => (
                <Card key={plugin.name}>
                  <CardContent className="flex items-start justify-between gap-3 p-4">
                    <div>
                      <div className="flex items-center gap-2 font-semibold">
                        {plugin.name}
                        {plugin.version && (
                          <span className="text-xs opacity-60">v{plugin.version}</span>
                        )}
                        <Badge tone={plugin.runtime_status === "enabled" ? "success" : "secondary"}>
                          {plugin.runtime_status}
                        </Badge>
                      </div>
                      <p className="mt-1 text-sm opacity-70">{plugin.description}</p>
                    </div>
                    <Button
                      size="sm"
                      ghost={plugin.runtime_status === "enabled"}
                      disabled={busy === plugin.name}
                      onClick={() =>
                        void togglePlugin(plugin.name, plugin.runtime_status === "enabled")
                      }
                    >
                      {plugin.runtime_status === "enabled" ? "Disable" : "Enable"}
                    </Button>
                  </CardContent>
                </Card>
              ))}
            </div>
          )}

          {tab === "mcp" && (
            <div className="space-y-2">
              {(catalog?.mcp || []).map((entry) => (
                <Card key={entry.name}>
                  <CardContent className="flex items-start justify-between gap-3 p-4">
                    <div>
                      <div className="flex items-center gap-2 font-semibold">
                        {entry.name}
                        <Badge tone="secondary">{entry.transport}</Badge>
                        {entry.installed && <Badge tone="success">installed</Badge>}
                      </div>
                      <p className="mt-1 text-sm opacity-70">{entry.description}</p>
                    </div>
                    <Button
                      size="sm"
                      disabled={entry.installed || busy === entry.name}
                      onClick={() => void installMcp(entry.name)}
                    >
                      {entry.installed ? "Installed" : busy === entry.name ? "Installing…" : "Install"}
                    </Button>
                  </CardContent>
                </Card>
              ))}
            </div>
          )}
        </>
      )}

      <Toast toast={toast} />
    </div>
  );
}
