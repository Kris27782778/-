import OrderTable from "@/components/seller/OrderTable";

export default function SellerOrdersPage() {
  return (
    <div className="flex flex-col gap-4">
      <h1 className="font-serif text-2xl font-bold">訂單管理</h1>
      <OrderTable />
    </div>
  );
}
