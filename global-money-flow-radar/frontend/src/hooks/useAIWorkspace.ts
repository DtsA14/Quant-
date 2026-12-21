"use client";

import { useCallback, useEffect, useState } from "react";
import {
  addCustomBeiTicker,
  approveRecommendedQuarantine,
  clearAllQuarantine,
  dismissBeiSuggestion,
  fetchAutoPipelineStatus,
  fetchNewsFeed,
  removeCustomBeiTicker,
  resolveQuarantineItem,
  runAIBrief,
  runAIExtract,
  runQuarantineCrossCheck,
  triggerAutoPipeline,
} from "@/lib/api";
import type {
  AIBriefResponse,
  AIExtractResponse,
  AIProvider,
  AutoPipelineStatus,
  BaseCurrency,
  ExtractedFlowOverride,
  ExtractedFundFlow,
  NewsFeedItem,
  ValidatedAutoRecord,
} from "@/types/radar";

export const PROVIDER_MODELS: Record<AIProvider, { label: string; value: string }[]> = {
  deepseek: [
    { label: "DeepSeek Flash · Cepat & Hemat", value: "deepseek-flash" },
    { label: "DeepSeek V4 Pro · Analisis Mendalam", value: "deepseek-v4-pro" },
  ],
  openrouter: [
    { label: "Llama 3.3 70B · Gratis", value: "meta-llama/llama-3.3-70b-instruct:free" },
    { label: "Qwen3 32B · Gratis", value: "qwen/qwen3-32b:free" },
    { label: "DeepSeek Chat V3 · OpenRouter", value: "deepseek/deepseek-chat-v3-0324" },
    { label: "Gemma 3 27B · Gratis", value: "google/gemma-3-27b-it:free" },
  ],
};

export const NEWS_TOPICS: {
  id: "all" | "global" | "indonesia" | "commodities" | "crypto";
  label: string;
}[] = [
  { id: "all", label: "Semua" },
  { id: "global", label: "Global" },
  { id: "indonesia", label: "Indonesia" },
  { id: "commodities", label: "Komoditas" },
  { id: "crypto", label: "Kripto" },
];

const SESSION_KEY_PREFIX = "gm_radar_byok_";

export interface UseAIWorkspaceParams {
  baseCurrency: BaseCurrency;
  onEnsureAuth: () => Promise<{ uid: string; idToken: string } | null>;
  onApproveFlowOverride: (item: ExtractedFlowOverride) => Promise<void>;
  onApproveFundFlow: (item: ExtractedFundFlow) => Promise<void>;
  onRefreshSnapshot?: () => Promise<void>;
}

export function useAIWorkspace({
  baseCurrency,
  onEnsureAuth,
  onApproveFlowOverride,
  onApproveFundFlow,
  onRefreshSnapshot,
}: UseAIWorkspaceParams) {
  const [provider, setProvider] = useState<AIProvider>("deepseek");
  const [apiKey, setApiKey] = useState<string>("");
  const [model, setModel] = useState<string>(PROVIDER_MODELS.deepseek[0].value);

  const [autoStatus, setAutoStatus] = useState<AutoPipelineStatus | null>(null);
  const [autoRunning, setAutoRunning] = useState(false);
  const [autoMsg, setAutoMsg] = useState<string | null>(null);
  const [resolvingId, setResolvingId] = useState<string | null>(null);

  const [newsTopic, setNewsTopic] = useState<"all" | "global" | "indonesia" | "commodities" | "crypto">("all");
  const [newsItems, setNewsItems] = useState<NewsFeedItem[]>([]);
  const [newsLoading, setNewsLoading] = useState(false);
  const [newsUpdatedAt, setNewsUpdatedAt] = useState<string | null>(null);

  const [focusNote, setFocusNote] = useState("");
  const [briefResult, setBriefResult] = useState<AIBriefResponse | null>(null);
  const [briefLoading, setBriefLoading] = useState(false);
  const [briefError, setBriefError] = useState<string | null>(null);

  // Clean investor-friendly default search topic (no truncated boolean programmer syntax)
  const [query, setQuery] = useState("Arus dana asing BBCA BMRI BBRI ADRO INCO");
  const [urlInput, setUrlInput] = useState("");
  const [pasteText, setPasteText] = useState("");
  const [enableWebSearch, setEnableWebSearch] = useState(true);
  const [targetType, setTargetType] = useState<"both" | "flow_override" | "fund_flow">("both");
  const [extractResult, setExtractResult] = useState<AIExtractResponse | null>(null);
  const [extractLoading, setExtractLoading] = useState(false);
  const [extractError, setExtractError] = useState<string | null>(null);
  const [savedKeys, setSavedKeys] = useState<Record<string, boolean>>({});
  const [approveMsg, setApproveMsg] = useState<string | null>(null);

  const [manualBeiTicker, setManualBeiTicker] = useState("");
  const [manualCategory, setManualCategory] = useState<"AUTO" | "INDONESIA" | "GLOBAL" | "COMMODITIES" | "CRYPTO">("AUTO");
  const [beiBusy, setBeiBusy] = useState<string | null>(null);
  const [beiMsg, setBeiMsg] = useState<string | null>(null);

  const loadAutoState = useCallback(async () => {
    try {
      const st = await fetchAutoPipelineStatus();
      setAutoStatus(st);
      if (st.latest_brief) {
        const autoBasis = (st.last_run?.base_currency === "USD" ? "USD" : "IDR") as BaseCurrency;
        const taggedBrief = {
          ...st.latest_brief,
          base_currency: st.latest_brief.base_currency || autoBasis,
        };
        setBriefResult((prev) => {
          if (!prev) return taggedBrief;
          const prevTs = Date.parse(prev.generated_at_utc || "") || 0;
          const nextTs = Date.parse(taggedBrief.generated_at_utc || "") || 0;
          return nextTs >= prevTs ? taggedBrief : prev;
        });
      }
    } catch {
      // ignore offline error
    }
  }, []);

  useEffect(() => {
    loadAutoState();
  }, [loadAutoState]);

  // Muat provider terakhir dari localStorage saat mount
  useEffect(() => {
    try {
      const savedProv = localStorage.getItem(`${SESSION_KEY_PREFIX}provider`);
      if (savedProv === "deepseek" || savedProv === "openrouter") {
        setProvider(savedProv);
      }
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    try {
      localStorage.setItem(`${SESSION_KEY_PREFIX}provider`, provider);
      const localKey = localStorage.getItem(`${SESSION_KEY_PREFIX}${provider}`);
      const legacySessionKey = sessionStorage.getItem(`${SESSION_KEY_PREFIX}${provider}`);
      const resolvedKey = localKey || legacySessionKey || "";
      if (!localKey && legacySessionKey) {
        localStorage.setItem(`${SESSION_KEY_PREFIX}${provider}`, legacySessionKey);
      }
      setApiKey(resolvedKey);

      const savedModel = localStorage.getItem(`${SESSION_KEY_PREFIX}model_${provider}`);
      setModel(savedModel || PROVIDER_MODELS[provider][0].value);
    } catch {
      setModel(PROVIDER_MODELS[provider][0].value);
    }
  }, [provider]);

  const handleModelChange = (val: string) => {
    setModel(val);
    try {
      localStorage.setItem(`${SESSION_KEY_PREFIX}model_${provider}`, val);
    } catch {
      // ignore
    }
  };

  const handleApiKeyChange = (val: string) => {
    setApiKey(val);
    try {
      if (val.trim()) {
        localStorage.setItem(`${SESSION_KEY_PREFIX}${provider}`, val);
      } else {
        localStorage.removeItem(`${SESSION_KEY_PREFIX}${provider}`);
      }
      sessionStorage.removeItem(`${SESSION_KEY_PREFIX}${provider}`);
    } catch {
      // ignore
    }
  };

  const handleClearApiKey = () => {
    setApiKey("");
    try {
      localStorage.removeItem(`${SESSION_KEY_PREFIX}${provider}`);
      sessionStorage.removeItem(`${SESSION_KEY_PREFIX}${provider}`);
    } catch {
      // ignore
    }
  };

  const loadNews = useCallback(async (topic: "all" | "global" | "indonesia" | "commodities" | "crypto") => {
    setNewsLoading(true);
    try {
      const res = await fetchNewsFeed(topic);
      setNewsItems(res.items || []);
      setNewsUpdatedAt(new Date().toISOString());
    } catch {
      setNewsItems([]);
    } finally {
      setNewsLoading(false);
    }
  }, []);

  useEffect(() => {
    loadNews(newsTopic);
  }, [newsTopic, loadNews]);

  const handleAddBeiTicker = async (cand: {
    ticker: string;
    category?: "AUTO" | "INDONESIA" | "GLOBAL" | "COMMODITIES" | "CRYPTO";
    name?: string;
    reason?: string;
    source_url?: string | null;
  }) => {
    const cleanTk = cand.ticker.trim().toUpperCase();
    if (!cleanTk) return;
    setBeiBusy(cleanTk);
    setBeiMsg(null);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setBeiMsg("Masuk dengan akun Google untuk menambahkan aset ke Radar.");
        return;
      }
      await addCustomBeiTicker(
        {
          ticker: cleanTk,
          category: cand.category || manualCategory,
          name: cand.name,
          reason: cand.reason,
          source_url: cand.source_url,
        },
        authCtx.idToken
      );
      setManualBeiTicker("");
      await loadAutoState();
      if (onRefreshSnapshot) await onRefreshSnapshot();
      setBeiMsg(`${cleanTk.replace(".JK", "")} berhasil ditambahkan ke Radar & langsung dihitung.`);
    } catch (err) {
      setBeiMsg(err instanceof Error ? err.message : `Gagal menambahkan ${cleanTk}`);
    } finally {
      setBeiBusy(null);
    }
  };

  const handleRemoveBeiTicker = async (ticker: string) => {
    setBeiBusy(`del:${ticker}`);
    setBeiMsg(null);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setBeiMsg("Masuk dengan akun Google untuk menghapus aset watchlist.");
        return;
      }
      await removeCustomBeiTicker(ticker, authCtx.idToken);
      await loadAutoState();
      if (onRefreshSnapshot) await onRefreshSnapshot();
      setBeiMsg(`${ticker.replace(".JK", "")} telah dihapus dari Watchlist.`);
    } catch (err) {
      setBeiMsg(err instanceof Error ? err.message : `Gagal menghapus ${ticker}`);
    } finally {
      setBeiBusy(null);
    }
  };

  const handleDismissBeiSuggestion = async (ticker: string) => {
    setBeiBusy(`dis:${ticker}`);
    setBeiMsg(null);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setBeiMsg("Masuk dengan akun Google untuk mengabaikan saran aset.");
        return;
      }
      await dismissBeiSuggestion(ticker, authCtx.idToken);
      await loadAutoState();
      setBeiMsg(`Saran ${ticker.replace(".JK", "")} diabaikan.`);
    } catch (err) {
      setBeiMsg(err instanceof Error ? err.message : `Gagal mengabaikan ${ticker}`);
    } finally {
      setBeiBusy(null);
    }
  };

  const handleTriggerAutoPipeline = async (mode: "daily" | "weekly" | "full") => {
    setAutoMsg(null);
    if (!apiKey.trim()) {
      setAutoMsg("Isi API Key terlebih dahulu di menu Pengaturan → Koneksi AI.");
      return;
    }
    setAutoRunning(true);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setAutoMsg("Masuk dengan akun Google untuk menjalankan pembaruan otomatis.");
        return;
      }
      const res = await triggerAutoPipeline(
        {
          provider,
          model,
          base_currency: baseCurrency,
          mode,
          enable_web_search: enableWebSearch,
        },
        apiKey,
        authCtx.idToken
      );
      setAutoMsg(
        `Pembaruan selesai: ${res.auto_applied_count} terverifikasi otomatis, ${res.quarantine_count} perlu tinjauan, ${res.rejected_count} ditolak.`
      );
      const fresh = await fetchAutoPipelineStatus();
      setAutoStatus(fresh);
      if (fresh.latest_brief) setBriefResult(fresh.latest_brief);
      if (onRefreshSnapshot) await onRefreshSnapshot();
    } catch (err) {
      setAutoMsg(err instanceof Error ? err.message : "Pembaruan gagal dijalankan");
    } finally {
      setAutoRunning(false);
    }
  };

  const handleResolveQuarantine = async (rec: ValidatedAutoRecord, action: "approve" | "dismiss") => {
    setResolvingId(rec.id);
    setAutoMsg(null);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setAutoMsg("Masuk dengan akun Google untuk memproses antrean tinjauan.");
        return;
      }
      if (action === "approve") {
        if (rec.kind === "flow_override") {
          await onApproveFlowOverride(rec.data as unknown as ExtractedFlowOverride).catch(() => null);
        } else if (rec.kind === "fund_flow") {
          await onApproveFundFlow(rec.data as unknown as ExtractedFundFlow).catch(() => null);
        }
      }
      await resolveQuarantineItem(rec.id, action, authCtx.idToken);
      const fresh = await fetchAutoPipelineStatus();
      setAutoStatus(fresh);
      setAutoMsg(
        action === "approve"
          ? "Data disetujui dan langsung diterapkan ke Radar."
          : "Item diabaikan dan dipindahkan ke riwayat."
      );
      if (onRefreshSnapshot) await onRefreshSnapshot();
    } catch (err) {
      setAutoMsg(err instanceof Error ? err.message : "Gagal memproses item");
    } finally {
      setResolvingId(null);
    }
  };

  const handleCrossCheckQuarantine = async () => {
    if (!apiKey.trim()) {
      setAutoMsg("Isi API Key di Pengaturan → Koneksi AI untuk menjalankan Verifikasi Ulang AI.");
      return;
    }
    setResolvingId("__crosscheck__");
    setAutoMsg(null);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setAutoMsg("Masuk dengan akun Google untuk menjalankan verifikasi ulang.");
        return;
      }
      const res = await runQuarantineCrossCheck({ provider, model }, apiKey.trim(), authCtx.idToken);
      const fresh = await fetchAutoPipelineStatus();
      setAutoStatus(fresh);
      if (res.promoted > 0 && onRefreshSnapshot) await onRefreshSnapshot();
      setAutoMsg(
        `Verifikasi ulang selesai: ${res.promoted} disetujui otomatis, ${res.auto_rejected} ditolak, ${res.quarantine_remaining} tersisa.`
      );
    } catch (err) {
      setAutoMsg(err instanceof Error ? err.message : "Gagal menjalankan verifikasi ulang");
    } finally {
      setResolvingId(null);
    }
  };

  const handleApproveRecommended = async () => {
    setResolvingId("__approve_rec__");
    setAutoMsg(null);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setAutoMsg("Masuk dengan akun Google untuk menyetujui data.");
        return;
      }
      const res = await approveRecommendedQuarantine(authCtx.idToken);
      const fresh = await fetchAutoPipelineStatus();
      setAutoStatus(fresh);
      if (res.approved_count > 0 && onRefreshSnapshot) await onRefreshSnapshot();
      setAutoMsg(`${res.approved_count} data direkomendasikan disetujui & masuk ke Radar.`);
    } catch (err) {
      setAutoMsg(err instanceof Error ? err.message : "Gagal menyetujui data");
    } finally {
      setResolvingId(null);
    }
  };

  const handleClearQuarantine = async () => {
    setResolvingId("__all__");
    setAutoMsg(null);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setAutoMsg("Masuk dengan akun Google untuk membersihkan antrean.");
        return;
      }
      const res = await clearAllQuarantine(authCtx.idToken);
      const fresh = await fetchAutoPipelineStatus();
      setAutoStatus(fresh);
      setAutoMsg(`${res.cleared_count} item diabaikan sekaligus.`);
    } catch (err) {
      setAutoMsg(err instanceof Error ? err.message : "Gagal membersihkan antrean");
    } finally {
      setResolvingId(null);
    }
  };

  const handleGenerateBrief = async () => {
    setBriefError(null);
    if (!apiKey.trim()) {
      setBriefError("Isi API Key di Pengaturan → Koneksi AI terlebih dahulu untuk menyusun ulang ringkasan.");
      return;
    }
    setBriefLoading(true);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setBriefError("Masuk dengan akun Google untuk memperbarui ringkasan.");
        return;
      }
      const res = await runAIBrief(
        {
          provider,
          model,
          base_currency: baseCurrency,
          focus_note: focusNote.trim() || undefined,
        },
        apiKey,
        authCtx.idToken
      );
      setBriefResult({
        ...res,
        base_currency: res.base_currency || baseCurrency,
      });
    } catch (err) {
      setBriefError(err instanceof Error ? err.message : "Gagal menyusun ringkasan");
    } finally {
      setBriefLoading(false);
    }
  };

  const handleRunExtract = async (e: React.FormEvent) => {
    e.preventDefault();
    setExtractError(null);
    setApproveMsg(null);
    if (!apiKey.trim()) {
      setExtractError("Isi API Key di Pengaturan → Koneksi AI terlebih dahulu.");
      return;
    }
    setExtractLoading(true);
    try {
      const authCtx = await onEnsureAuth();
      if (!authCtx) {
        setExtractError("Masuk dengan akun Google untuk menjalankan ekstraksi berita.");
        return;
      }
      const urls = urlInput
        .split(/\r?\n|,/)
        .map((u) => u.trim())
        .filter((u) => u.startsWith("http://") || u.startsWith("https://"))
        .slice(0, 3);

      const res = await runAIExtract(
        {
          provider,
          model,
          target_type: targetType,
          text: pasteText.trim() || undefined,
          query: query.trim() || undefined,
          urls: urls.length > 0 ? urls : undefined,
          enable_web_search: enableWebSearch,
        },
        apiKey,
        authCtx.idToken
      );
      setExtractResult(res);
      setSavedKeys({});
    } catch (err) {
      setExtractError(err instanceof Error ? err.message : "Ekstraksi berita gagal berjalan");
    } finally {
      setExtractLoading(false);
    }
  };

  const handleApproveOverrideClick = async (ov: ExtractedFlowOverride, idx: number) => {
    setApproveMsg(null);
    try {
      await onApproveFlowOverride(ov);
      setSavedKeys((prev) => ({ ...prev, [`ov-${idx}`]: true }));
      setApproveMsg(`Arus dana ${ov.ticker.replace(".JK", "")} berhasil disimpan ke Radar.`);
    } catch (err) {
      setApproveMsg(err instanceof Error ? err.message : "Gagal menyimpan data");
    }
  };

  const handleApproveFundClick = async (ff: ExtractedFundFlow, idx: number) => {
    setApproveMsg(null);
    try {
      await onApproveFundFlow(ff);
      setSavedKeys((prev) => ({ ...prev, [`ff-${idx}`]: true }));
      setApproveMsg(`Arus dana ${ff.provider} (${ff.asset_class}) berhasil disimpan.`);
    } catch (err) {
      setApproveMsg(err instanceof Error ? err.message : "Gagal menyimpan data");
    }
  };

  return {
    provider,
    setProvider,
    apiKey,
    handleApiKeyChange,
    handleClearApiKey,
    model,
    setModel: handleModelChange,
    autoStatus,
    autoRunning,
    autoMsg,
    resolvingId,
    loadAutoState,
    newsTopic,
    setNewsTopic,
    newsItems,
    newsLoading,
    newsUpdatedAt,
    loadNews,
    focusNote,
    setFocusNote,
    briefResult,
    briefLoading,
    briefError,
    handleGenerateBrief,
    query,
    setQuery,
    urlInput,
    setUrlInput,
    pasteText,
    setPasteText,
    enableWebSearch,
    setEnableWebSearch,
    targetType,
    setTargetType,
    extractResult,
    extractLoading,
    extractError,
    savedKeys,
    approveMsg,
    handleRunExtract,
    handleApproveOverrideClick,
    handleApproveFundClick,
    manualBeiTicker,
    setManualBeiTicker,
    manualCategory,
    setManualCategory,
    beiBusy,
    beiMsg,
    handleAddBeiTicker,
    handleRemoveBeiTicker,
    handleDismissBeiSuggestion,
    handleTriggerAutoPipeline,
    handleResolveQuarantine,
    handleCrossCheckQuarantine,
    handleApproveRecommended,
    handleClearQuarantine,
  };
}

export type AIWorkspaceState = ReturnType<typeof useAIWorkspace>;
