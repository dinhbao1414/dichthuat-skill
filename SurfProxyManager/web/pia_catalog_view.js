(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.PiaCatalogView = factory();
})(typeof self === "object" ? self : this, function () {
  function filterAndPage(catalog, query, sort, page, pageSize) {
    const q = String(query || "").trim().toLowerCase();
    const rows = catalog.filter((server) => !q || [
      server.name, server.region_name, server.region_id, server.country,
      server.country_code, server.ip, server.cn, server.endpoint,
    ].join(" ").toLowerCase().includes(q));
    rows.sort((a, b) => {
      if (sort === "physical") {
        const diff = Number(Boolean(a.geo)) - Number(Boolean(b.geo));
        if (diff !== 0) return diff;
      } else if (sort === "port_forward") {
        const diff = Number(Boolean(b.port_forward)) - Number(Boolean(a.port_forward));
        if (diff !== 0) return diff;
      }
      return String(a.region_name || a.name).localeCompare(String(b.region_name || b.name))
        || String(a.name).localeCompare(String(b.name));
    });
    const size = Math.max(1, Number(pageSize) || 200);
    const pages = Math.max(1, Math.ceil(rows.length / size));
    const currentPage = Math.min(Math.max(0, Number(page) || 0), pages - 1);
    return {
      rows: rows.slice(currentPage * size, (currentPage + 1) * size),
      total: rows.length,
      page: currentPage,
      pages,
    };
  }

  function groupCountries(catalog) {
    const groups = new Map();
    catalog.forEach((server) => {
      const key = server.country_code || server.country || "??";
      let group = groups.get(key);
      if (!group) {
        group = {
          code: key,
          name: server.country || key,
          count: 0,
          regions: new Set(),
          physicalCount: 0,
        };
        groups.set(key, group);
      }
      group.count += 1;
      if (server.region_id) group.regions.add(server.region_id);
      if (!server.geo) group.physicalCount += 1;
    });
    return [...groups.values()]
      .map((g) => ({
        code: g.code,
        name: g.name,
        count: g.count,
        regionCount: g.regions.size,
        physicalCount: g.physicalCount,
      }))
      .sort((a, b) => a.name.localeCompare(b.name));
  }

  return { filterAndPage, groupCountries };
});
