"use strict";

// Shared helpers for rendering parameter input forms and populating dropdowns
// from registry metadata. Used by ui.js (backtest tab) and compare.js (compare tab).

/**
 * Render parameter inputs for a selected registry entry.
 *
 * @param {Object}      registry    - Registry object (e.g. STRATEGY_REGISTRY).
 * @param {string}      selectedKey - The selected key in the registry.
 * @param {HTMLElement}  container   - DOM element to render inputs into.
 * @param {string|null}  idPrefix   - Optional prefix for input id/label-for attributes.
 *                                    When null, inputs get no id (use data-param-key instead).
 */
function renderParameterInputs(registry, selectedKey, container, idPrefix) {

    container.innerHTML = "";
    const entry = registry[selectedKey];

    if (!entry) {
        return;
    }

    for (const param of entry.parameters) {

        const group = document.createElement("div");
        group.className = "form-group";

        const label = document.createElement("label");
        if (idPrefix) {
            label.setAttribute("for", idPrefix + param.key);
        }
        label.textContent = param.label;

        const input = document.createElement("input");
        input.type = param.type;
        if (idPrefix) {
            input.id = idPrefix + param.key;
        }
        input.className = "form-input";
        input.dataset.paramKey = param.key;
        input.value = param.default;

        if (param.min !== undefined) {
            input.min = param.min;
        }

        if (param.step !== undefined) {
            input.step = param.step;
        }

        group.appendChild(label);
        group.appendChild(input);
        container.appendChild(group);

    }

}

/**
 * Populate a <select> element from a registry.
 *
 * @param {HTMLSelectElement} selectElement - The <select> to populate.
 * @param {Object}            registry     - Registry object to iterate.
 * @param {string|null}       noneLabel    - If provided, prepend a "none" option with this text.
 */
function populateDropdown(selectElement, registry, noneLabel) {

    selectElement.innerHTML = "";

    if (noneLabel) {
        const opt = document.createElement("option");
        opt.value = "none";
        opt.textContent = noneLabel;
        selectElement.appendChild(opt);
    }

    for (const [key, entry] of Object.entries(registry)) {

        const opt = document.createElement("option");
        opt.value = key;
        opt.textContent = entry.label;
        selectElement.appendChild(opt);

    }

}
