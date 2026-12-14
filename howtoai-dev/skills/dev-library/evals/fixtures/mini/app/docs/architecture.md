# Architecture

## Order approval

When a Purchase Order is approved, `OrderService` updates the Orders table and publishes the
order-approved message, which the Order approval workflow waits for. The screen calls /api/order/{id}.
