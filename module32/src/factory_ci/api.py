import asyncio, os
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
app = FastAPI(title="Factory CI lab")
class Production(BaseModel):
    planned: float = 480
    downtime: float = 60
    ideal_seconds: float = 30
    total: int = 700
    good: int = 680
@app.get('/health')
async def health(): return {'status':'UP'}
@app.post('/factory/oee')
async def oee(p: Production):
    if not (0 <= p.downtime < p.planned and p.ideal_seconds > 0 and 0 <= p.good <= p.total and p.total > 0):
        raise HTTPException(422, 'Invalid production data')
    runtime = p.planned-p.downtime
    availability = runtime/p.planned
    performance = p.ideal_seconds*p.total/(runtime*60)
    quality = p.good/p.total
    return {'oee': availability*performance*quality*100, 'total':p.total,'good':p.good}
