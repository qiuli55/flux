import { useCallback, useEffect, useRef, useState } from "react";

import { FLUX_AUTH_CHANGED, getAuth } from "../../api/auth";
import {
  authorizeBuiltinMessage,
  fetchBuiltinModelStatus,
  fetchBuiltinOffers,
  rememberBuiltinDevice,
  resolveBuiltinDevice,
  type BuiltinDevice,
  type BuiltinModelStatus,
  type BuiltinOffer,
  type PaidMessageAuthorization,
} from "../../api/builtinModels";

export function useBuiltinModelSelection(runtime: string) {
  const [offers, setOffers] = useState<BuiltinOffer[]>([]);
  const [status, setStatus] = useState<BuiltinModelStatus | null>(null);
  const [selectedModel, setSelectedModel] = useState("");
  const [devices, setDevices] = useState<BuiltinDevice[]>([]);
  const [deviceId, setDeviceId] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [loginRequired, setLoginRequired] = useState(false);
  const generation = useRef(0);

  const load = useCallback(async () => {
    const current = ++generation.current;
    setLoading(true);
    setError("");
    setOffers([]);
    setStatus(null);
    setDevices([]);
    setDeviceId("");
    if (!getAuth()) {
      setSelectedModel("");
      setLoginRequired(true);
      setLoading(false);
      return;
    }
    setLoginRequired(false);
    try {
      const [account, device] = await Promise.all([fetchBuiltinModelStatus(), resolveBuiltinDevice()]);
      const catalog = account.state === "ready" || account.state === "zero_balance" || account.state === "rate_limited" ? await fetchBuiltinOffers(runtime) : [];
      if (current !== generation.current) return;
      setStatus(account);
      setOffers(catalog);
      setDevices(device.devices);
      setDeviceId(device.selected);
      setSelectedModel((previous) => catalog.some((offer) => offer.model === previous) ? previous : "");
    } catch (reason) {
      if (current === generation.current) setError(reason instanceof Error ? reason.message : "内置模型暂不可用");
    } finally {
      if (current === generation.current) setLoading(false);
    }
  }, [runtime]);

  useEffect(() => {
    void load();
    return () => { generation.current += 1; };
  }, [load]);

  useEffect(() => {
    const changed = () => {
      setSelectedModel("");
      void load();
    };
    window.addEventListener(FLUX_AUTH_CHANGED, changed);
    return () => window.removeEventListener(FLUX_AUTH_CHANGED, changed);
  }, [load]);

  const selectedOffer = offers.find((offer) => offer.model === selectedModel) ?? null;
  const selectModel = useCallback((model: string) => {
    if (!getAuth()) {
      setLoginRequired(true);
      return;
    }
    setSelectedModel(model);
  }, []);
  const authorize = useCallback(async (): Promise<(PaidMessageAuthorization & { offer: BuiltinOffer }) | null> => {
    if (!selectedOffer) throw new Error("内置模型目录暂不可用，请刷新后重新选择，未切换其他费用来源");
    if (!status || !["ready", "zero_balance", "rate_limited"].includes(status.state)) throw new Error("内置模型尚未开通，请稍后再试");
    if (status.balance_minor === null) throw new Error("内置模型余额暂不可用，请重新查询后再发送");
    if (status.balance_minor <= 0) throw new Error("内置模型余额不足，请先充值");
    if (!status.models.some((model) => model.id === selectedOffer.model)) throw new Error("所选内置模型当前不可用，请重新选择");
    if (!deviceId) throw new Error("请选择当前账号下用于执行的设备");
    return { ...await authorizeBuiltinMessage(selectedOffer, deviceId), offer: selectedOffer };
  }, [selectedOffer, status, deviceId]);

  const authorizeTask = useCallback(async (task: { model_source?: string; model?: string | null }) => {
    if (task.model_source !== "flux") return null;
    const model = task.model?.trim() ?? "";
    if (!model || !offers.some((offer) => offer.model === model)) {
      throw new Error("当前内置模型目录无法确认本次选择，请恢复连接后重试");
    }
    if (!status || !["ready", "zero_balance", "rate_limited"].includes(status.state) || status.balance_minor === null || status.balance_minor <= 0 ||
      !status.models.some((item) => item.id === model)) {
      throw new Error("内置模型状态或余额已变化，请重新查询后再发送");
    }
    if (!deviceId) throw new Error("请选择当前账号下用于执行的设备");
    if (selectedModel !== model) setSelectedModel(model);
    return authorizeBuiltinMessage(offers.find((offer) => offer.model === model)!, deviceId);
  }, [offers, selectedModel, deviceId, status]);

  const chooseDevice = useCallback((id: string) => {
    setDeviceId(id);
    if (id) rememberBuiltinDevice(id);
  }, []);

  return { offers, status, selectedOffer, selectedModel, setSelectedModel: selectModel, devices, deviceId, chooseDevice, error, loading, loginRequired, authorize, authorizeTask, reload: load };
}
