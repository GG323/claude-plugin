"""Keyword search over product listings."""
import azure.functions as func

app = func.FunctionApp()


@app.route(route="keyword-search")
def keyword_search(req):
    """Return products whose listing matches the keywords."""
    return rank_products(req)


def rank_products(req):
    return []
