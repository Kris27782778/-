import OrderTable from "@/components/seller/OrderTable";

export default function SellerOrdersPage() {
  return (
    <div className="flex flex-col gap-3">
      <h1 className="text-lg font-bold">訂單管理</h1>
      <OrderTable />
    </div>
  );
}
