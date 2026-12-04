(() => {
  async function loadSkills(context, profile) {
    const payload = await context.api(
      `/api/client/profile-skills?profile_id=${encodeURIComponent(profile.profile_id)}`,
    );
    return (payload.skills || [])
      .filter(item => item.selected)
      .map(item => item.skill_id);
  }

  function locale(context) {
    return String(
      context.locale || context.language || context.lang
      || document.documentElement.lang || navigator.language || "zh-Hans",
    );
  }

  function conversationModel(profile, conversation = {}) {
    return String(
      conversation?.actual_model || conversation?.model_id
      || profile?.active_claim?.provider_model || "",
    ).trim();
  }

  async function conversationTitle(context, profile, conversation = {}) {
    const claim = profile?.active_claim || {};
    let provider = String(
      claim.provider_name || claim.provider_label || claim.display_name || "",
    ).trim();
    if (!provider && claim.provider_id) {
      try {
        const payload = await context.api(
          `/api/client/agent-models?runtime_kind=${encodeURIComponent(
            profile?.runtime?.runtime_kind || "server"
          )}`,
        );
        const match = (payload.providers || []).find(item => (
          item.provider_id === claim.provider_id
        ));
        provider = String(match?.label || match?.display_name || "").trim();
      } catch (_) {
        // A missing Provider catalog must not expose an internal provider id.
      }
    }
    const model = conversationModel(profile, conversation);
    if (provider && model) return `${provider} · ${model}`;
    if (model) return model;
    if (provider) return provider;
    return context.t("智能体助手");
  }

  async function mountChatKit(context, profile, host, status, options = {}) {
    if (!window.FTProfileChatKit) {
      throw new Error(context.t("Agent 对话组件尚未加载"));
    }
    const [skills] = await Promise.all([
      loadSkills(context, profile),
      window.FTProfileChatKit.load(),
    ]);
    if (!window.FTProfileAgentRuntimeControls) {
      throw new Error(context.t("Agent 运行设置组件尚未加载"));
    }
    const identity = document.createElement("div");
    identity.className = "ft-chat-identity";
    const header = document.createElement("div");
    header.className = "ft-chat-identity-heading";
    const label = document.createElement("strong");
    label.textContent = context.t("智能体助手");
    const profileGroup = document.createElement("span");
    profileGroup.className = "ft-chat-profile-group";
    const link = document.createElement("a");
    link.className = "ft-chat-profile-link";
    link.textContent = profile.alias || profile.title || profile.profile_id;
    link.href = options.profileHref;
    link.addEventListener("click", event => {
      event.preventDefault();
      options.onOpenProfile(profile);
    });
    profileGroup.append(link);
    header.append(label, profileGroup);
    const modelLabel = document.createElement("span");
    modelLabel.className = "ft-chat-model-label";
    identity.append(header, modelLabel);
    const runtimeControls = window.FTProfileAgentRuntimeControls.create(profile, context, {
      embedded: true,
      onChange: conversation => { void refreshTitle(conversation); },
    });
    let selectedConversation = null;
    let target = null;
    let chatOptions = null;
    let titleRevision = 0;
    const refreshTitle = async conversation => {
      selectedConversation = conversation || selectedConversation;
      if (!target || !chatOptions) return;
      const revision = ++titleRevision;
      const title = await conversationTitle(context, profile, selectedConversation || {});
      if (revision !== titleRevision || !target || !chatOptions) return;
      modelLabel.textContent = title;
      chatOptions = {
        ...chatOptions,
        header: {enabled: true, title: {enabled: true, text: title}},
      };
      target.setOptions(chatOptions);
    };
    const adapter = window.FTProfileChatKit.create(profile, context, {
      skills,
      onConversationChange: conversation => {
        selectedConversation = conversation?.conversation || null;
        runtimeControls.setConversation(conversation);
        void refreshTitle(selectedConversation);
      },
      onRuntimeEvent: runtimeControls.observeEvent,
    });
    await adapter.prepare?.();
    const transport = window.FTXpertTransport.create(adapter, {
      capabilities: async () => {
        const payload = await context.api(`/api/client/profile-skills?profile_id=${encodeURIComponent(profile.profile_id)}`);
        return {skills: (payload.skills || []).filter(item => item.selected).map(item => ({
          id: item.skill_id, label: item.title || item.name || item.skill_id,
          description: item.description || "", workspaceId: profile.profile_id,
        })), plugins: [], subAgents: [], workspaces: [], connectors: []};
      },
      upload: async file => {
        const query = new URLSearchParams({profile_id: profile.profile_id, path: "uploads", filename: file.name, chat_attachment: "1"});
        return context.api(`/api/client/profile-workspace/upload?${query}`, {
          method: "POST", body: file, headers: {"Content-Type": "application/octet-stream"},
        });
      },
      preview: async (file, conversationID) => {
        const payload = {object_kind: "profile_workspace", profile_id: profile.profile_id,
          path: file.workspacePath};
        const issued = await context.api("/api/transfers/objects/download-access", {
          method: "POST", body: JSON.stringify(payload),
        });
        const access = issued.access || {};
        if (!access.url || !access.bearer) throw new Error("附件下载授权无效");
        const response = await fetch(access.url, {credentials: "omit", redirect: "error",
          headers: {Authorization: `Bearer ${access.bearer}`}});
        if (!response.ok) throw new Error(`附件读取失败: HTTP ${response.status}`);
        const blob = await response.blob();
        return new Blob([blob], {type: issued.object?.content_type || file.mimeType || blob.type});
      },
      mountControls(kind, slot) {
        if (kind === "profile") slot.replaceChildren(identity);
        if (kind === "settings") {
          runtimeControls.refresh?.();
          slot.replaceChildren(runtimeControls.element);
          void runtimeControls.loadModels?.().catch(() => {});
        }
      },
      runtimeStatus: async () => (await context.api(
        `/api/client/profile-agent?profile_id=${encodeURIComponent(profile.profile_id)}`,
      )).status || {},
    });
    const chatStage = document.createElement("div");
    chatStage.className = "profile-chatkit-stage";
    target = document.createElement("xpertai-chatkit");
    target.className = "profile-chatkit";
    // Xpert loads the selected thread and joins its active run. A second
    // host polling loop would race that stream and reload its partial history.
    const title = await conversationTitle(context, profile, selectedConversation || {});
    modelLabel.textContent = title;
    chatOptions = {
      frameUrl: `/app-static/vendor/xpert-chatkit/index.html?ft_channel=${transport.key}`,
      api: {
        apiUrl: `${location.origin}/ft-profile-bridge/`,
        // An opaque UI readiness marker, never a provider credential.
        getClientSecret: async () => ({secret: "cs-x-factor-tester", xpertId: "profile"}),
      },
      locale: adapter.locale || locale(context),
      history: {enabled: true, showDelete: true, showRename: true},
      ...(adapter.initialThread ? {initialThread: adapter.initialThread} : {}),
      header: {
        enabled: true,
        title: {enabled: true, text: title},
      },
      startScreen: {
        greeting: context.t("可以向这个研究 Agent 提问"),
        prompts: [
          {label: context.t("查看下一步"), prompt: context.t("请根据当前研究状态告诉我下一步")},
          {label: context.t("检查研究状态"), prompt: context.t("请检查当前研究身份的状态")},
        ],
      },
      composer: {
        placeholder: context.t("输入要交给 Agent 的研究问题…"),
        attachments: {enabled: true, maxSize: 64 * 1024 * 1024},
        models: [],
      },
    };
    target.setOptions(chatOptions);
    target.addEventListener("chatkit.ready", () => {
      status.textContent = context.t("Agent 对话已连接");
    });
    target.addEventListener("chatkit.error", event => {
      const error = event.detail?.error;
      status.textContent = `${context.t("Agent 对话发生错误")}: ${
        error?.message || context.t("请检查 Agent 状态")}`;
    });
    chatStage.append(target);
    host.replaceChildren(chatStage);
    return {
      adapter,
      runtimeControls,
      chat: target,
      dispose() {
        transport.dispose();
      },
    };
  }

  async function mount(context, profile, container, options = {}) {
    if (!container) throw new Error(context.t("助手面板尚未准备好，请重试。"));
    if (profile.runtime?.runtime_kind !== "server") {
      throw new Error(context.t("当前 Profile 不是服务器运行"));
    }
    const status = document.createElement("p");
    status.className = "settings-muted profile-agent-status";
    status.setAttribute("aria-live", "polite");
    const host = document.createElement("div");
    host.className = "profile-chatkit-host";
    host.dataset.ftKeepConnectedOnTabSave = "true";
    host.setAttribute("aria-live", "polite");
    status.textContent = context.t("正在加载 Agent 对话…");
    container.replaceChildren(status, host);
    const mounted = await mountChatKit(context, profile, host, status, options);
    let disposed = false;
    return {
      chat: mounted.chat,
      dispose() {
        if (disposed) return;
        disposed = true;
        mounted.dispose();
        mounted.adapter.dispose();
        mounted.runtimeControls.dispose();
        container.replaceChildren();
      },
    };
  }

  window.FTAgentChat = {conversationModel, conversationTitle, mount};
})();
