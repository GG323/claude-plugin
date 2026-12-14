export class OrderClient {
  getOrder(id: number) {
    let url_ = this.baseUrl + "/api/order/{id}";
    return this.http.fetch(url_);
  }
}
