// Test the offline table and filter logic with the data embedded in the local HTML.
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const html = fs.readFileSync("results.html", "utf8");
const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)];
assert.equal(scripts.length, 1);
const elements = {};
for (const [,id] of html.matchAll(/\bid="(\w+)"/g)) {
    elements[id] = {value: "", selectedIndex: 0, querySelectorAll: () => []};
}
const scope = vm.createContext({document: {getElementById: id => elements[id]}});
elements.group.value = "G2-W";
vm.runInContext(scripts[0][1], scope, {timeout: 3000});
const nrows = id => elements[id].innerHTML.match(/<tr>/g)?.length || 0;
assert.equal(nrows("overall"), 4);
assert.equal(nrows("bounds"), 4);
assert.equal(nrows("effects"), 3);
assert.equal(nrows("tasks"), 49);
assert.ok(elements.modes.innerHTML.includes('class="active" data-k="cs"'));
for (const m of ["ru", "resolved", "cs"]) {
    scope.mode(m);
    assert.equal(nrows("effects"), 3);
    assert.doesNotMatch(elements.effects.innerHTML, /NaN|undefined/);
}
for (const [g, sizes] of [["G1", [49,14,0,6,29]], ["G2-W", [49,4,6,16,23]], ["G2-W+", [49,8,6,12,23]]]) {
    elements.group.value = g;
    sizes.forEach((size, index) => {
        elements.filter.selectedIndex = index;
        scope.update();
        assert.equal(nrows("tasks"), size);
    });
}
elements.search.value = "068";
elements.filter.selectedIndex = 0;
scope.update();
assert.equal(nrows("tasks"), 1);
for (const id of ["overall", "bounds", "tasks"]) {
    assert.doesNotMatch(elements[id].innerHTML, /NaN|undefined/);
}
console.log("Offline HTML verified: automatic CS default, 3 contrasts, 4 groups, 49 tasks and 15 filters.");
