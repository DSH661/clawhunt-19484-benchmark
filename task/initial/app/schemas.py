"""Pydantic request schemas."""
from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class OrderLineIn(BaseModel):
    product_id: int
    warehouse_id: int
    quantity: int = Field(gt=0, le=10000)


class CreateOrderRequest(BaseModel):
    customer_name: str = Field(min_length=1, max_length=128)
    lines: list[OrderLineIn] = Field(min_length=1, max_length=50)


class TransitionRequest(BaseModel):
    status: str = Field(min_length=1, max_length=16)


class QuantityUpdate(BaseModel):
    quantity: int = Field(gt=0, le=10000)
