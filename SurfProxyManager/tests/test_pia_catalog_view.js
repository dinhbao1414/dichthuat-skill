const assert = require("assert");
const { filterAndPage, groupCountries } = require("../web/pia_catalog_view");

const catalog = Array.from({ length: 451 }, (_, i) => ({
  id: `reg_${i % 10}:198.51.100.${(i % 200) + 1}`,
  region_id: `reg_${i % 10}`,
  region_name: i % 2 ? `US State ${i % 10}` : `JP Tokyo ${i % 10}`,
  name: `Server ${String(i + 1).padStart(3, "0")}`,
  country: i % 2 ? "United States" : "Japan",
  country_code: i % 2 ? "US" : "JP",
  ip: `198.51.100.${(i % 200) + 1}`,
  cn: `Server-${1000 + i}-0a`,
  endpoint: `198.51.100.${(i % 200) + 1}:1337`,
  geo: i % 3 === 0,
  port_forward: i % 4 === 0,
  status: "online",
}));

const first = filterAndPage(catalog, "", "name", 0, 200);
assert.strictEqual(first.rows.length, 200);
assert.strictEqual(first.total, 451);
assert.strictEqual(first.pages, 3);

const filtered = filterAndPage(catalog, "tokyo", "physical", 0, 200);
assert.strictEqual(filtered.rows.length, 200);
assert.ok(filtered.rows.every((server) => server.region_name.includes("Tokyo")));
assert.strictEqual(filtered.rows[0].geo, false);

const pf = filterAndPage(catalog, "", "port_forward", 0, 200);
assert.strictEqual(pf.rows[0].port_forward, true);

const last = filterAndPage(catalog, "", "name", 2, 200);
assert.strictEqual(last.rows.length, 51);

const countries = groupCountries(catalog);
assert.strictEqual(countries.length, 2);
assert.strictEqual(countries[0].count + countries[1].count, 451);
assert.strictEqual(countries[0].code, "JP");
assert.strictEqual(countries[1].code, "US");
assert.strictEqual(countries[0].regionCount, 5);
assert.strictEqual(countries[1].regionCount, 5);

console.log("pia_catalog_view: OK");
