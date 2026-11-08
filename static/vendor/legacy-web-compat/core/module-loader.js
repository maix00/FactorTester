(() => {
  const scripts = new Map();
  const styles = new Map();
  let manifestRequest;

  function assetURL(relative) {
    const root = document.querySelector("[data-tr-web-app]");
    let version = "";
    try {
      const versions = JSON.parse(root?.dataset.trAssetVersions || "{}");
      version = versions[`compat-static/${relative}`] || "";
    } catch (_) {
      version = "";
    }
    const query = version ? `?v=${encodeURIComponent(version)}` : "";
    return `/app-static/compat-static/${relative}${query}`;
  }

  function manifest() {
    if (!manifestRequest) {
      manifestRequest = fetch(assetURL("module-manifest.json"), {
        credentials: "same-origin",
        cache: "no-store",
      }).then(response => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return response.json();
      }).catch(error => {
        manifestRequest = null;
        throw error;
      });
    }
    return manifestRequest;
  }

  function orderedGroups(names, value) {
    const result = [];
    const visited = new Set();
    const visiting = new Set();
    function visit(rawName) {
      const name = String(rawName || "").trim();
      if (!name || visited.has(name)) return;
      if (!Object.prototype.hasOwnProperty.call(value.groups || {}, name)) {
        throw new Error(`Compatibility module group is not declared: ${name}`);
      }
      if (visiting.has(name)) throw new Error(`Compatibility module dependency cycle: ${name}`);
      visiting.add(name);
      for (const dependency of value.group_dependencies?.[name] || []) visit(dependency);
      visiting.delete(name);
      visited.add(name);
      result.push(name);
    }
    for (const name of names || []) visit(name);
    return result;
  }

  function loadScript(relative) {
    if (scripts.has(relative)) return scripts.get(relative);
    const pending = new Promise((resolve, reject) => {
      const node = document.createElement("script");
      node.src = assetURL(relative);
      node.async = false;
      node.dataset.ftLazyModule = relative;
      node.onload = resolve;
      node.onerror = () => {
        node.remove();
        reject(new Error(`Could not load compatibility module ${relative}`));
      };
      document.head.append(node);
    }).catch(error => {
      scripts.delete(relative);
      throw error;
    });
    scripts.set(relative, pending);
    return pending;
  }

  function loadStyle(relative) {
    if (styles.has(relative)) return styles.get(relative);
    const pending = new Promise((resolve, reject) => {
      const node = document.createElement("link");
      node.rel = "stylesheet";
      node.href = assetURL(relative);
      node.dataset.ftLazyStyle = relative;
      node.onload = resolve;
      node.onerror = () => {
        node.remove();
        reject(new Error(`Could not load compatibility stylesheet ${relative}`));
      };
      document.head.append(node);
    }).catch(error => {
      styles.delete(relative);
      throw error;
    });
    styles.set(relative, pending);
    return pending;
  }

  async function loadGroups(names) {
    const value = await manifest();
    for (const group of orderedGroups(names, value)) {
      await Promise.all((value.group_styles?.[group] || []).map(loadStyle));
      for (const relative of value.groups[group] || []) await loadScript(relative);
    }
  }

  window.FTStaticLoader = Object.freeze({loadGroups});
})();
