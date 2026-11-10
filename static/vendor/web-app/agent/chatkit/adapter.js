(() => {
  const P = window.FTProfileChatKitProtocol;
  const C = window.FTProfileChatKitConversations;
  const S = window.FTProfileChatKitStream;
  const CHATKIT_SCRIPT =
    "/app-static/vendor/xpert-chatkit/xpert-chatkit.js?v=20d26e03";
  const CHATKIT_ENDPOINT = "/api/client/profile-agent/chatkit";
  let scriptLoad = null;

  async function load() {
    if (customElements.get("xpertai-chatkit")) return;
    if (!scriptLoad) {
      scriptLoad = new Promise((resolve, reject) => {
        const existing = document.querySelector(
          `script[src="${CHATKIT_SCRIPT}"]`,
        );
        if (existing) {
          existing.addEventListener("load", resolve, {once: true});
          existing.addEventListener("error", () => reject(
            new Error("Xpert ChatKit 本地资源加载失败"),
          ), {once: true});
          return;
        }
        const script = document.createElement("script");
        script.src = CHATKIT_SCRIPT;
        script.async = true;
        script.onload = resolve;
        script.onerror = () => reject(new Error("Xpert ChatKit 本地资源加载失败"));
        document.head.append(script);
      }).then(() => customElements.whenDefined("xpertai-chatkit"));
    }
    return scriptLoad;
  }

  async function fetchAdapter(profileState, input, init = {}) {
    const body = await P.parseBody(input, init);
    const operation = P.operation(body);
    if (!operation) return window.fetch(input, init);
    const params = body?.params && typeof body.params === "object"
      ? body.params : (body || {});

    function rememberPage(state, page) {
      state.items = page.items;
      state.itemPage = page;
    }

    if (operation === "threads.list") {
      const conversations = await C.loadConversations(profileState);
      return P.jsonResponse(P.page(conversations.map(conversation => {
        const state = C.conversationState(profileState, conversation);
        return P.threadObject(state, {
          includeItems: false,
        });
      })));
    }
    if (operation === "threads.get_by_id") {
      const state = await C.getConversation(
        profileState, C.conversationIDFrom(params), true,
      );
      const page = await S.stableAuthoritativePage(state);
      rememberPage(state, page);
      return P.jsonResponse(P.threadObject(
        {...state, items: page.items, itemPage: page},
      ));
    }
    if (operation === "items.detail") {
      const state = await C.getConversation(profileState, C.conversationIDFrom(params), false);
      const page = await S.authoritativePage(state, {
        view: "timeline", after: params.after || "", limit: 1,
      });
      return P.jsonResponse(P.page(page.items));
    }
    if (operation === "items.list") {
      const state = await C.getConversation(
        profileState, C.conversationIDFrom(params), false,
      );
      const page = params.after
        ? await S.authoritativePage(state, params)
        : await S.stableAuthoritativePage(state);
      rememberPage(state, page);
      return P.jsonResponse(P.page(page.items, page));
    }
    if (operation === "threads.update") {
      const state = await C.getConversation(
        profileState, C.conversationIDFrom(params), false,
      );
      await C.updateConversation(profileState, state, {
        title: String(params.title || "").trim(),
      });
      return P.jsonResponse(P.threadObject(state));
    }
    if (operation === "threads.delete") {
      const state = await C.getConversation(
        profileState, C.conversationIDFrom(params), false,
      );
      await C.deleteConversation(profileState, state, S.closeSource);
      return P.jsonResponse({});
    }
    if (operation === "threads.steer") {
      const state = await C.getConversation(profileState, C.conversationIDFrom(params), false);
      const text = P.extractInputText(params);
      if (!text) return P.jsonResponse({error: "消息不能为空"}, 400);
      if (!state.active || !state.turnID) return P.jsonResponse({error: "Steer target turn has ended"}, 409);
      if (state.turnID !== params.turn_id) {
        return P.jsonResponse({error: "目标运行已结束或已改变，请重新发送"}, 409);
      }
      await S.rpc(state, "turn/steer", {
        threadId: state.threadID, turnId: state.turnID, requireActiveTurn: true,
        input: [{type: "text", text}],
      });
      return P.jsonResponse({run_id: state.turnID, status: "running"});
    }
    if (operation === "threads.stop") {
      const state = await C.getConversation(
        profileState, C.conversationIDFrom(params), false,
      );
      if (state.threadID && state.turnID) {
        await S.rpc(state, "turn/interrupt", {
          threadId: state.threadID, turnId: state.turnID,
        });
      }
      S.closeSource(state);
      return P.jsonResponse({});
    }
    if (operation === "threads.create" || operation === "threads.add_user_message" || operation === "threads.resume") {
      const text = P.extractInputText(params);
      const requestedID = C.conversationIDFrom(params);
      const state = requestedID
        ? await C.getConversation(profileState, requestedID, true)
        : await C.createConversation(profileState);
      if (operation === "threads.create" && !text) {
        return P.jsonResponse(P.threadObject(state));
      }
      if (Array.isArray(params.skill_ids)) {
        const allowed = new Set(profileState.skills);
        if (params.skill_ids.some(id => !allowed.has(id))) return P.jsonResponse({error: "技能未在当前 Profile 启用"}, 400);
        state.skills = [...params.skill_ids];
      }
      const controller = new AbortController();
      if (init.signal) {
        if (init.signal.aborted) controller.abort();
        else init.signal.addEventListener(
          "abort", () => controller.abort(), {once: true},
        );
      }
      const stream = new ReadableStream({
        start: streamController => {
          S.streamTurn(
            streamController,
            state,
            profileState,
            {...params, resume: operation === "threads.resume"},
            controller.signal,
            C.updateConversation,
          ).catch(error => {
            if (!controller.signal.aborted) S.writeError?.(streamController, error);
          }).finally(() => streamController.close());
        },
        cancel: () => { controller.abort(); S.closeSource(state); },
      });
      return new Response(stream, {
        headers: {
          "Content-Type": "text/event-stream; charset=utf-8",
          "Cache-Control": "no-store",
        },
      });
    }
    return P.jsonResponse({error: `Unsupported ChatKit operation: ${operation}`}, 400);
  }

  function create(profile, context, options = {}) {
    const profileState = C.profileStateFor(profile, context, options.skills || []);
    profileState.onConversationChange = options.onConversationChange;
    profileState.runtimeObserver = options.onRuntimeEvent;
    for (const state of profileState.conversations.values()) {
      state.runtimeObserver = profileState.runtimeObserver;
    }
    return {
      fetch: (input, init) => fetchAdapter(profileState, input, init),
      endpoint: CHATKIT_ENDPOINT,
      locale: P.chatLocale(context),
      prepare: () => C.loadConversations(profileState),
      get initialThread() { return profileState.selectedID || null; },
      dispose() {
        C.dispose(profileState, S.closeSource);
      },
    };
  }

  window.FTProfileChatKit = Object.freeze({load, create});
})();
