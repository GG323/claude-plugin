import { OrderCard } from "./OrderCard";

export const OrderList = () => {
  const load = (id: number) => axios.get(`${API_URL}/api/order/${id}`);
  const first = loadOrder(1);
  return <OrderCard title="Orders" />;
};
