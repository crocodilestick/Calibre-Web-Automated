/**
 * waits until queue is finished, meaning the book is done loading
 * @param callback
 */
function qFinished(callback){
    let timeout=setInterval(()=>{
        if (reader && reader.rendition && reader.rendition.q && reader.rendition.q.running === undefined) {
            clearInterval(timeout);
            callback();
        }
        },300
    )
}

// null until the book's locations are generated: there is no percentage yet.
function calculateProgress(){
    if (!reader || !reader.rendition || !reader.rendition.location || !reader.rendition.location.end) {
        return null;
    }
    let data=reader.rendition.location.end;
    if (!data || !data.cfi || !epub || !epub.locations) {
        return null;
    }
    let fraction=epub.locations.percentageFromCfi(data.cfi);
    if (fraction === null || fraction === undefined || isNaN(fraction)) {
        return null;
    }
    return Math.round(fraction*100);
}

// Set once the saved or synced position has been restored. Before that, the
// first page's pushState would store a position that was never read.
let progressRestored=false;

// register new event emitter locationchange that fires on urlchange
// source: https://stackoverflow.com/a/52809105/21941129
(() => {
    let oldPushState = history.pushState;
    history.pushState = function pushState() {
        let ret = oldPushState.apply(this, arguments);
        window.dispatchEvent(new Event('locationchange'));
        return ret;
    };

    let oldReplaceState = history.replaceState;
    history.replaceState = function replaceState() {
        let ret = oldReplaceState.apply(this, arguments);
        window.dispatchEvent(new Event('locationchange'));
        return ret;
    };

    window.addEventListener('popstate', () => {
        window.dispatchEvent(new Event('locationchange'));
    });
})();

window.addEventListener('locationchange',()=>{
    let newPos=calculateProgress();
    if (newPos === null) {
        return;
    }
    if (progressDiv) {
        progressDiv.textContent=newPos+"%";
    }
    // Save progress to localStorage per book
    if (progressRestored && window.calibre && window.calibre.bookUrl) {
        // Use bookUrl as a unique key, or use bookid if available
        let bookKey = window.calibre.bookUrl;
        localStorage.setItem("calibre.reader.progress." + bookKey, newPos);
    }
});

var epub=ePub(calibre.bookUrl)

let progressDiv=document.getElementById("progress");

qFinished(()=>{
    if (!epub || !epub.locations) {
        return;
    }
    epub.locations.generate().then(()=> {
        // Restore progress from localStorage if available
        if (window.calibre && window.calibre.bookUrl && reader && reader.rendition) {
            let bookKey = window.calibre.bookUrl;
            let savedProgress = localStorage.getItem("calibre.reader.progress." + bookKey);
            let hasBookmark = window.calibre.bookmark && window.calibre.bookmark.length > 0;
            // "0" may be left from a first open before this fix; it holds no
            // position, so the synced one can still apply.
            if (savedProgress && parseInt(savedProgress, 10) > 0) {
                // Try to jump to the saved progress (percentage)
                let percentage = parseInt(savedProgress, 10) / 100;
                let cfi = epub.locations.cfiFromPercentage(percentage);
                if (cfi) {
                    reader.rendition.display(cfi);
                }
            } else if (!hasBookmark && window.calibre.kosyncPercent !== null && window.calibre.kosyncPercent !== undefined) {
                let kosyncPercent = parseFloat(window.calibre.kosyncPercent);
                if (!isNaN(kosyncPercent) && kosyncPercent > 0) {
                    let percentage = kosyncPercent / 100;
                    let cfi = epub.locations.cfiFromPercentage(percentage);
                    if (cfi) {
                        reader.rendition.display(cfi);
                    }
                }
            }
        }
        progressRestored=true;
        window.dispatchEvent(new Event('locationchange'))
    });
})
