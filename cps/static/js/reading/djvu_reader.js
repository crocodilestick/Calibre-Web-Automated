/* This file is part of the Calibre-Web (https://github.com/janeczku/calibre-web)
 *    Copyright (C) 2021 Ozzieisaacs
 *
 *  This program is free software: you can redistribute it and/or modify
 *  it under the terms of the GNU General Public License as published by
 *  the Free Software Foundation, either version 3 of the License, or
 *  (at your option) any later version.
 *
 *  This program is distributed in the hope that it will be useful,
 *  but WITHOUT ANY WARRANTY; without even the implied warranty of
 *  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 *  GNU General Public License for more details.
 *
 *  You should have received a copy of the GNU General Public License
 *  along with this program. If not, see <http://www.gnu.org/licenses/>.
 */

var DJVU_CONTEXT = {
        background: "#666",
        uiHideDelay: 1500,
};

/* The web app shows this page in a frame and keeps the place. The viewer has no
 * events of its own, so its page box in the toolbar is read and used instead. */
(function () {
    if (window.parent === window) {
        return;
    }
    var known = 0;

    function pageBox() {
        return document.querySelectorAll(".toolbar select")[1];
    }

    setInterval(function () {
        var box = pageBox();
        if (!box || !box.options.length) {
            return;
        }
        var page = box.selectedIndex + 1;
        if (page && page !== known) {
            window.parent.postMessage(
                {cwaViewer: known ? "page" : "ready", page: page, pages: box.options.length},
                window.location.origin);
            known = page;
        }
    }, 250);

    window.addEventListener("message", function (e) {
        var box = pageBox();
        if (e.source !== window.parent || e.origin !== window.location.origin || !box || !e.data || !e.data.cwaGoTo) {
            return;
        }
        box.selectedIndex = e.data.cwaGoTo - 1;
        box.dispatchEvent(new Event("change", {bubbles: true}));
    });
})();
