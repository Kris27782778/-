"use client";

import SellerDashboard, { type SellerApi } from "@/components/system2/seller/SellerDashboard";
import {
  mockApplyAction,
  mockConfirmDivisor,
  mockDivisorStatus,
  mockPreviewPrice,
  mockSellerOrders,
} from "@/lib/system2-seller-mocks";

// 預覽頁用模擬 API；正式頁面改傳呼叫 B 的 REST API 的版本
const mockApi: SellerApi = {
  applyAction: mockApplyAction,
  previewPrice: mockPreviewPrice,
  confirmDivisor: mockConfirmDivisor,
};

export default function SellerPreview() {
  return (
    <SellerDashboard
      initialOrders={mockSellerOrders}
      initialDivisor={mockDivisorStatus}
      api={mockApi}
    />
  );
}
