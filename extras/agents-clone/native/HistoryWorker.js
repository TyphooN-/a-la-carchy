// Staged after the shared history validator. Neither the full journal nor its
// source identities cross back into the GUI. A selection never re-parses it.
var cachedReport = null;
WorkerScript.onMessage = function (request) {
    if (request.type === 'clear') {
        cachedReport = null;
        return;
    }
    if (request.type === 'load') {
        cachedReport = request.text ? parseHistory(request.text, pinnedSeries) : null;
        var data = cachedReport && cachedReport.data;
        WorkerScript.sendMessage({type:'loaded', revision:request.revision,
            report:{state:cachedReport ? cachedReport.state : 'unavailable',
                    data:data ? {timezone:data.timezone, observedAt:data.observedAt} : null}});
        return;
    }
    var view = selectDatedHistory(cachedReport, request.local, request.clock,
        {metric:request.metric, grain:request.grain, mode:request.mode}, Date.now());
    // All scopes retain counts of known and missing sources, not their IDs.
    view.sources = [];
    view.selectedSources = [];
    WorkerScript.sendMessage({type:'view', revision:request.revision, selection:request.selection, view:view});
};
